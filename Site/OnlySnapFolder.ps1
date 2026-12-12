param([switch]$CompileOnly, [Alias('Worker')][switch]$Server)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::InputEncoding = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Threading;

public abstract class OnlySnapFolderDesktop
{
    public abstract IntPtr Foreground();
    public abstract bool IsMinimized(IntPtr window);
    public abstract void Restore(IntPtr window);
    public abstract bool RequestForeground(IntPtr window);
    public abstract bool SafeForAlt();
    public abstract uint SendAltPair();
    public abstract void ReleaseAlt();
    public abstract void Pause();
}

public static class OnlySnapFolderFocus
{
    private static bool WaitForForeground(OnlySnapFolderDesktop desktop, IntPtr window)
    {
        for (int attempt = 0; attempt < 4; attempt++)
        {
            if (desktop.Foreground() == window) return true;
            desktop.Pause();
        }
        return desktop.Foreground() == window;
    }

    public static bool Focus(OnlySnapFolderDesktop desktop, IntPtr window)
    {
        IntPtr previousForeground = desktop.Foreground();
        if (previousForeground == window) return true;
        // Restoring an already maximized window would resize it unnecessarily.
        if (desktop.IsMinimized(window)) desktop.Restore(window);
        bool accepted = desktop.RequestForeground(window);
        if (desktop.Foreground() == window || (accepted && WaitForForeground(desktop, window))) return true;

        // A refused native request needs no acknowledgement delay. Ordinary
        // mouse motion does not cancel the user's explicit Open folder action.
        // A changed foreground, held keys, drag or active menu still prevents Alt.
        if (desktop.Foreground() != previousForeground || !desktop.SafeForAlt()) return false;

        uint inserted = desktop.SendAltPair();
        if (inserted == 1) desktop.ReleaseAlt(); // Never leave a partial Alt-down held.
        if (inserted != 2) return desktop.Foreground() == window;
        desktop.RequestForeground(window);
        return WaitForForeground(desktop, window);
    }
}

public sealed class OnlySnapWindowsFolderDesktop : OnlySnapFolderDesktop
{
    [StructLayout(LayoutKind.Sequential)]
    private struct Rect { public int left, top, right, bottom; }
    [StructLayout(LayoutKind.Sequential)]
    private struct GuiThreadInfo
    {
        public uint cbSize, flags;
        public IntPtr active, focus, capture, menuOwner, moveSize, caret;
        public Rect caretRect;
    }
    [StructLayout(LayoutKind.Sequential)]
    private struct MouseInput
    {
        public int dx, dy;
        public uint mouseData, flags, time;
        public UIntPtr extraInfo;
    }
    [StructLayout(LayoutKind.Sequential)]
    private struct KeyboardInput
    {
        public ushort virtualKey, scan;
        public uint flags, time;
        public UIntPtr extraInfo;
    }
    [StructLayout(LayoutKind.Explicit)]
    private struct InputUnion
    {
        [FieldOffset(0)] public MouseInput mouse;
        [FieldOffset(0)] public KeyboardInput keyboard;
    }
    [StructLayout(LayoutKind.Sequential)]
    private struct Input { public uint type; public InputUnion data; }

    [DllImport("user32.dll")] private static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] private static extern bool IsIconic(IntPtr window);
    [DllImport("user32.dll")] private static extern bool ShowWindowAsync(IntPtr window, int command);
    [DllImport("user32.dll")] private static extern bool SetForegroundWindow(IntPtr window);
    [DllImport("user32.dll")] private static extern short GetAsyncKeyState(int key);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr window, out uint processId);
    [DllImport("user32.dll")] private static extern bool GetGUIThreadInfo(uint threadId, ref GuiThreadInfo info);
    [DllImport("user32.dll", SetLastError = true)] private static extern uint SendInput(uint count, Input[] inputs, int size);

    public override IntPtr Foreground() { return GetForegroundWindow(); }
    public override bool IsMinimized(IntPtr window) { return IsIconic(window); }
    public override void Restore(IntPtr window) { ShowWindowAsync(window, 9); }
    public override bool RequestForeground(IntPtr window) { return SetForegroundWindow(window); }
    public override void Pause() { Thread.Sleep(15); }
    public override bool SafeForAlt()
    {
        int[] keys = { 0x10, 0x11, 0x12, 0x5B, 0x5C, 0x01, 0x02, 0x04, 0x05, 0x06 };
        foreach (int key in keys) if ((GetAsyncKeyState(key) & 0x8000) != 0) return false;
        IntPtr foreground = GetForegroundWindow();
        if (foreground == IntPtr.Zero) return false;
        uint processId;
        uint threadId = GetWindowThreadProcessId(foreground, out processId);
        if (threadId == 0) return false;
        GuiThreadInfo info = new GuiThreadInfo();
        info.cbSize = (uint)Marshal.SizeOf(typeof(GuiThreadInfo));
        if (!GetGUIThreadInfo(threadId, ref info)) return false;
        return (info.flags & 0x1E) == 0 && info.capture == IntPtr.Zero &&
            info.menuOwner == IntPtr.Zero && info.moveSize == IntPtr.Zero;
    }
    private static Input Alt(bool up)
    {
        Input input = new Input();
        input.type = 1;
        input.data.keyboard.virtualKey = 0x12;
        input.data.keyboard.flags = up ? 2u : 0u;
        return input;
    }
    public override uint SendAltPair()
    {
        return SendInput(2, new Input[] { Alt(false), Alt(true) }, Marshal.SizeOf(typeof(Input)));
    }
    public override void ReleaseAlt()
    {
        SendInput(1, new Input[] { Alt(true) }, Marshal.SizeOf(typeof(Input)));
    }
}
'@

if ($CompileOnly) {
    @{ compiled = $true } | ConvertTo-Json -Compress
    return
}

function Write-OnlySnapResponse($response) {
    [Console]::WriteLine(($response | ConvertTo-Json -Compress -Depth 4))
    [Console]::Out.Flush()
}

function Find-OnlySnapFolder([string]$target) {
    try { $windows = @($script:OnlySnapShell.Windows()) }
    catch {
        # Explorer may have restarted since this helper was prewarmed. Rebuild
        # only the COM connection and repeat this read; never replay an open.
        $script:OnlySnapShell = New-Object -ComObject Shell.Application
        $windows = @($script:OnlySnapShell.Windows())
    }
    $windows | Where-Object {
        try { $_.Document.Folder.Self.Path.TrimEnd('\') -ieq $target } catch { $false }
    } | Select-Object -First 1
}

function Open-OnlySnapFolder([string]$target) {
    try {
        if (-not $target -or -not [System.IO.Path]::IsPathRooted($target) -or
            -not [System.IO.Directory]::Exists($target)) { throw 'Folder unavailable.' }
        $target = [System.IO.Path]::GetFullPath($target).TrimEnd('\')
        $window = Find-OnlySnapFolder $target
        if (-not $window) { $script:OnlySnapShell.Open($target) | Out-Null }
        for ($attempt = 0; -not $window -and $attempt -lt 40; $attempt++) {
            Start-Sleep -Milliseconds 75
            $window = Find-OnlySnapFolder $target
        }
        if (-not $window -or [IntPtr]$window.HWND -eq [IntPtr]::Zero) {
            return @{ opened = $false; foreground = $false; error = 'window_not_found' }
        }
        $focused = [OnlySnapFolderFocus]::Focus($script:OnlySnapDesktop, [IntPtr]$window.HWND)
        return @{ opened = $true; foreground = [bool]$focused }
    } catch {
        return @{ opened = $false; foreground = $false; error = 'open_failed' }
    }
}

$script:OnlySnapShell = New-Object -ComObject Shell.Application
$script:OnlySnapDesktop = New-Object OnlySnapWindowsFolderDesktop
if ($Server) {
    # Compile and initialize once. Each request contains data, never shell code.
    # Materialize Explorer's existing windows and folder paths before the first
    # click. Warmup only reads desktop state; it never opens or activates a window.
    try { $null = Find-OnlySnapFolder '' } catch { }
    try {
        $warmForeground = $script:OnlySnapDesktop.Foreground()
        if ($warmForeground -ne [IntPtr]::Zero) {
            $null = $script:OnlySnapDesktop.IsMinimized($warmForeground)
        }
        $null = $script:OnlySnapDesktop.SafeForAlt()
    } catch { }
    Write-OnlySnapResponse @{ event = 'ready'; protocol = 1 }
    while ($null -ne ($line = [Console]::ReadLine())) {
        $requestId = $null
        try {
            $request = $line | ConvertFrom-Json
            if ($null -eq $request -or $request.id -isnot [string] -or
                $request.id.Length -lt 1 -or $request.id.Length -gt 128) { throw 'Invalid request.' }
            $requestId = $request.id
            if ($request.action -eq 'ping') {
                $response = @{ opened = $false; foreground = $false; pong = $true }
            } elseif ($request.action -eq 'open' -and $request.folder -is [string]) {
                $response = Open-OnlySnapFolder $request.folder
            } else { throw 'Invalid request.' }
        } catch {
            $response = @{ opened = $false; foreground = $false; error = 'invalid_request' }
        }
        $response.id = $requestId
        Write-OnlySnapResponse $response
    }
    return
}

# Retain the single-request entry point for diagnostics and compatibility.
$result = Open-OnlySnapFolder $env:ONLYSNAP_OPEN_FOLDER
Write-OnlySnapResponse $result
if (-not $result.opened) { exit 1 }
