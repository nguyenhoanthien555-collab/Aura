"""Owned, visible scratch window for live Phase 18 setup and drift injection."""


def owned_save_dialog(process_name, owner_title, window_class):
    return (process_name.casefold()=='notepad.exe' and 'aura18-' in owner_title.casefold()
            and window_class=='#32770')


def dismiss_owned_save_dialogs():
    """Cancel only owned Notepad Save As dialogs between trials; retain buffers."""
    import ctypes
    from ctypes import wintypes
    import time
    import psutil
    from tools.builtins.desktop import default_window_source
    user32=ctypes.windll.user32
    user32.GetAncestor.argtypes=[wintypes.HWND,wintypes.UINT]
    user32.GetAncestor.restype=wintypes.HWND
    user32.PostMessageW.argtypes=[wintypes.HWND,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM]
    count=0
    source=default_window_source()
    for window in source.windows() if source else []:
        if window.title.casefold() not in ('save as','save as…','lưu như','lưu thành'):
            continue
        owner=user32.GetAncestor(window.handle,3)
        title=ctypes.create_unicode_buffer(512)
        cls=ctypes.create_unicode_buffer(128)
        user32.GetWindowTextW(owner,title,len(title))
        user32.GetClassNameW(window.handle,cls,len(cls))
        if not owned_save_dialog(psutil.Process(window.pid).name(),title.value,cls.value):
            continue
        if not user32.PostMessageW(window.handle,0x0010,0,0):
            raise RuntimeError('Owned scratch dialog could not be dismissed')
        deadline=time.monotonic()+1
        while user32.IsWindowVisible(window.handle) and time.monotonic()<deadline:
            time.sleep(.02)
        if user32.IsWindowVisible(window.handle):
            raise RuntimeError('Owned scratch dialog did not dismiss')
        count+=1
    return count


class ScratchWindow:
    def __init__(self, executor=None):
        import os
        from tools.builtins.desktop import default_window_source
        self.source=default_window_source()
        if self.source is None:
            raise RuntimeError('Interactive window source unavailable')
        # The existing Windows source attaches to winsta0/default. Do this
        # BEFORE Tk owns windows: SetThreadDesktop cannot move an existing GUI.
        self.source.windows()
        self.pid=os.getpid()
        self.executor=executor
        self.focus_clicks=0
        import tkinter as tk
        self.root = tk.Tk()
        self.root.title('Aura Phase 18 Scratch Target')
        self.root.geometry(f'{self.root.winfo_screenwidth()}x{self.root.winfo_screenheight()}+0+0')
        self.label = tk.Label(self.root, text='AURA PHASE 18\nScratch acceptance window',
                              background='#17365d', foreground='white', font=('Arial', 36))
        self.label.pack(fill='both', expand=True)
        self.show()

    def show(self):
        import ctypes
        import time
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        self.root.update()
        own=next((window for window in self.source.windows()
                  if window.pid==self.pid and window.title=='Aura Phase 18 Scratch Target'),None)
        if own is None:
            raise RuntimeError('Scratch target is not on the interactive desktop')
        self.root.attributes('-topmost',True)
        self.root.update()
        deadline=time.monotonic()+.15
        while time.monotonic()<deadline:
            self.source.focus(own.handle)
            self.root.update()
            if any(window.handle==own.handle and window.foreground for window in self.source.windows()):
                self.root.attributes('-topmost',False)
                ctypes.windll.dwmapi.DwmFlush()
                return
            time.sleep(.02)
        # Windows can refuse SetForegroundWindow for a background test runner.
        # A single consent-bound click on the verified owned title bar is setup,
        # outside every trial; it never targets the previously active app.
        from ctypes import wintypes
        from tools.executor import ToolExecutor,ToolPolicy,current_confirm_callback
        from tools.registry import ToolRegistry
        from tools.builtins.input import ClickMouseTool,default_input_synthesizer
        if self.executor is None:
            from core.capabilities.factory import register_core_capabilities
            register_core_capabilities()
            self.executor=ToolExecutor(ToolRegistry([ClickMouseTool(default_input_synthesizer(),self.source)]),
                ToolPolicy(enabled=True,allowed=frozenset({'click_mouse'}),auto_approve=frozenset()))
        user32=ctypes.windll.user32
        rect=wintypes.RECT()
        if not user32.GetWindowRect(own.handle,ctypes.byref(rect)):
            raise RuntimeError('Scratch target bounds unavailable')
        arguments={'x':rect.left+100,'y':rect.top+12}
        user32.WindowFromPoint.argtypes=[wintypes.POINT]
        user32.WindowFromPoint.restype=wintypes.HWND
        def approve(tool,args):
            hit=user32.WindowFromPoint(wintypes.POINT(arguments['x'],arguments['y']))
            return (tool.name=='click_mouse' and args==arguments and user32.GetAncestor(hit,3)==own.handle)
        ctypes.windll.dwmapi.DwmFlush()
        confirmation=current_confirm_callback.set(approve)
        try:
            from concurrent.futures import ThreadPoolExecutor
            from contextvars import copy_context
            def execute():
                self.source.windows()  # Attach this worker before its ownership check.
                return self.executor.execute('click_mouse',arguments,require_confirmation=True)
            with ThreadPoolExecutor(max_workers=1) as pool:
                future=pool.submit(copy_context().run,execute)
                # GetWindowText on our own window must be serviced by Tk's
                # owner thread while ToolExecutor waits on its helper.
                while not future.done():
                    self.root.update()
                    time.sleep(.01)
                result=future.result()
        finally:
            current_confirm_callback.reset(confirmation)
        deadline=time.monotonic()+1
        while time.monotonic()<deadline:
            self.root.update()
            if any(window.handle==own.handle and window.foreground for window in self.source.windows()):
                break
            time.sleep(.01)
        self.root.attributes('-topmost',False)
        ctypes.windll.dwmapi.DwmFlush()
        if not result.ok or not any(window.handle==own.handle and window.foreground for window in self.source.windows()):
            raise RuntimeError('Scratch target could not obtain verified foreground')
        self.focus_clicks+=1

    def change(self):
        self.label.configure(background='#b3212d', text='AURA PHASE 18\nControlled screen drift')
        self.show()

    def pump(self):
        self.root.update()

    def close(self):
        self.root.destroy()
