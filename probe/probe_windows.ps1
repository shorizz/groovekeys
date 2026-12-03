<#
groovekeys Phase 0 probe (Windows, Lenovo IdeaPad / ThinkBook).

Finds the keyboard backlight through Lenovo's EnergyDrv driver, reports its
levels and whether admin is needed, then flashes it at increasing speeds and
measures how fast it can reliably switch. The original level is always restored.

Usage (from the repo folder):
  powershell -ExecutionPolicy Bypass -File probe\probe_windows.ps1            # full test (flashes keys)
  powershell -ExecutionPolicy Bypass -File probe\probe_windows.ps1 -ReadOnly  # detect + read only

EnergyDrv IOCTL values come from SaltwaterC/KeyboardBacklightForLenovo (MIT).
#>
param([switch]$ReadOnly)

$ErrorActionPreference = 'Stop'

Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;

public static class GsKb {
    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    static extern SafeFileHandle CreateFile(string name, uint access, uint share, IntPtr sa,
                                            uint disposition, uint flags, IntPtr template);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool DeviceIoControl(SafeFileHandle h, uint code, byte[] inBuf, int inSize,
                                       byte[] outBuf, int outSize, out int returned, IntPtr ov);
    [DllImport("winmm.dll")] public static extern uint timeBeginPeriod(uint ms);
    [DllImport("winmm.dll")] public static extern uint timeEndPeriod(uint ms);

    const uint IOCTL = 0x83102144;      // EnergyDrv: same code for get and set
    static SafeFileHandle h;

    // Returns 0 on success, otherwise the Win32 error (2 = not present, 5 = access denied).
    public static int Open() {
        h = CreateFile(@"\\.\EnergyDrv", 0xC0000000, 3, IntPtr.Zero, 3, 0, IntPtr.Zero);
        return h.IsInvalid ? Marshal.GetLastWin32Error() : 0;
    }
    public static void Close() { if (h != null) h.Dispose(); }

    // Raw 32-bit status. Known values (low 16 bits): 1 off, 3 low, 5 high, 7 auto.
    public static uint GetRaw() {
        byte[] o = new byte[16]; int n;
        if (!DeviceIoControl(h, IOCTL, BitConverter.GetBytes(0x32u), 4, o, 16, out n, IntPtr.Zero))
            throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
        if (n < 4) throw new Exception("GET returned " + n + " bytes");
        return BitConverter.ToUInt32(o, 0);
    }
    public static int Get() {
        switch (GetRaw() & 0xFFFF) { case 1: return 0; case 3: return 1; case 5: return 2; case 7: return 3; }
        return -1;
    }
    public static void Set(int level) {
        if (level < 0 || level > 2) throw new ArgumentOutOfRangeException("level");
        byte[] o = new byte[16]; int n;
        uint payload = 0x33u | ((uint)level << 16);
        if (!DeviceIoControl(h, IOCTL, BitConverter.GetBytes(payload), 4, o, 16, out n, IntPtr.Zero))
            throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
    }
}
'@

$names = @{ 0 = 'Off'; 1 = 'Low'; 2 = 'High'; 3 = 'Auto'; -1 = 'Unknown' }
$report = New-Object System.Collections.Generic.List[string]
function Say($s) { Write-Host $s; $report.Add($s) }
function Stats($ms) {
    $s = $ms | Sort-Object
    $p = { param($q) $s[[math]::Min($s.Count - 1, [math]::Floor($q * $s.Count))] }
    '{0:N2} ms median, {1:N2} ms p95, {2:N2} ms max' -f (& $p 0.5), (& $p 0.95), ($s[-1])
}

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
$cs = Get-CimInstance Win32_ComputerSystem
Say "== groovekeys probe =="
Say ("Machine : {0} {1} ({2})" -f $cs.Manufacturer, $cs.Model, $cs.SystemFamily)
Say ("Windows : {0}" -f (Get-CimInstance Win32_OperatingSystem).Version)
Say ("Admin   : {0}" -f $isAdmin)

# Lenovo Vantage DLL (fallback route), just report if present.
$dll = Get-ChildItem -Path "$env:ProgramData\Lenovo", "${env:ProgramFiles}\Lenovo", "${env:ProgramFiles(x86)}\Lenovo" `
        -Filter 'Keyboard_Core.dll' -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
Say ("Vantage Keyboard_Core.dll : {0}" -f $(if ($dll) { $dll.FullName } else { 'not found' }))

$err = [GsKb]::Open()
if ($err -ne 0) {
    $why = switch ($err) { 2 { 'driver not present' } 5 { 'access denied, try again as admin' } default { "Win32 error $err" } }
    Say "EnergyDrv : FAILED to open ($why)"
    Say "RESULT    : NO-GO on EnergyDrv"
    $report | Set-Content -Encoding utf8 (Join-Path $PSScriptRoot 'probe-report.txt')
    exit 1
}
Say "EnergyDrv : opened OK"

$raw = [GsKb]::GetRaw(); $orig = [GsKb]::Get()
Say ("Current   : {0} (raw 0x{1:X8})" -f $names[$orig], $raw)

if ($ReadOnly) {
    Say "ReadOnly mode: no flashing done."
    [GsKb]::Close()
    $report | Set-Content -Encoding utf8 (Join-Path $PSScriptRoot 'probe-report.txt')
    exit 0
}

Write-Host "`nWatch your keyboard! Flashing starts in 2 s (Ctrl+C is safe; the light gets restored)."
Start-Sleep 2
[void][GsKb]::timeBeginPeriod(1)
try {
    # 1. Level sweep: does every level stick?
    Say "`n-- Levels --"
    foreach ($lv in 0, 1, 2, 1, 0) {
        [GsKb]::Set($lv); Start-Sleep -Milliseconds 400
        $got = [GsKb]::Get()
        Say ("set {0,-4} -> reads {1,-7} {2}" -f $names[$lv], $names[$got], $(if ($got -eq $lv) { 'ok' } else { 'MISMATCH' }))
    }

    # 2. Switch time: how long one Set call takes, and how long until Get confirms it.
    Say "`n-- Switch time (40 switches) --"
    $call = @(); $confirm = @()
    $sw = [Diagnostics.Stopwatch]::new()
    for ($i = 0; $i -lt 40; $i++) {
        $lv = if ($i % 2) { 0 } else { 2 }
        $sw.Restart(); [GsKb]::Set($lv); $call += $sw.Elapsed.TotalMilliseconds
        while ([GsKb]::Get() -ne $lv -and $sw.ElapsedMilliseconds -lt 500) { }
        $confirm += $sw.Elapsed.TotalMilliseconds
        Start-Sleep -Milliseconds 30
    }
    Say ("Set call      : " + (Stats $call))
    Say ("Set->confirmed: " + (Stats $confirm))

    # 3. Rate test: toggle Off/High for 3 s per rate, check each switch read back correctly.
    Say "`n-- Rate test (Off<->High, 3 s each) --"
    $best = 0
    foreach ($rate in 5, 10, 15, 20, 30, 50) {
        $period = 1000.0 / $rate; $n = [int](3 * $rate); $bad = 0
        $sw.Restart()
        for ($i = 0; $i -lt $n; $i++) {
            $lv = if ($i % 2) { 0 } else { 2 }
            [GsKb]::Set($lv)
            if ([GsKb]::Get() -ne $lv) { $bad++ }
            $next = ($i + 1) * $period
            while ($sw.Elapsed.TotalMilliseconds -lt $next) {
                $left = $next - $sw.Elapsed.TotalMilliseconds
                if ($left -gt 2) { Start-Sleep -Milliseconds 1 }
            }
        }
        $actual = $n / $sw.Elapsed.TotalSeconds
        $ok = ($bad -eq 0 -and $actual -ge 0.95 * $rate)
        if ($ok) { $best = $rate }
        Say ("{0,3}/s target -> {1,5:N1}/s achieved, {2} misreads  {3}" -f $rate, $actual, $bad, $(if ($ok) { 'ok' } else { 'FAIL' }))
        [GsKb]::Set(0); Start-Sleep -Milliseconds 700
    }
    Say ("`nMax reliable rate: {0}/s  (want 15+)" -f $best)
    Say ("RESULT: {0}" -f $(if ($best -ge 15) { 'GO' } elseif ($best -gt 0) { 'MAYBE (slow)' } else { 'NO-GO' }))
}
finally {
    [void][GsKb]::timeEndPeriod(1)
    try {
        if ($orig -in 0, 1, 2) { [GsKb]::Set($orig); Say ("Restored to {0}" -f $names[$orig]) }
        else { [GsKb]::Set(0); Say "Original was Auto/unknown; left Off. Press Fn+Space to set it back." }
    } catch { Say "WARNING: restore failed: $_" }
    [GsKb]::Close()
    $report | Set-Content -Encoding utf8 (Join-Path $PSScriptRoot 'probe-report.txt')
    Write-Host "`nReport saved to probe\probe-report.txt. Did the keys visibly blink at each rate?"
}
