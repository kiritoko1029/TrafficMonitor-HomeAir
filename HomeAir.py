import ctypes
import queue
import sys
import threading
import time
import tkinter as tk
from ctypes import wintypes
from tkinter import messagebox, ttk

import qrcode
from sensors import (Cloud, INTERVALS, METRICS, PROFILE, REGIONS, SNAPSHOT, discover, failure_message,
                     identity, load_profile, poll, publish, save_profile)

kernel = ctypes.WinDLL('kernel32', use_last_error=True)
kernel.CreateEventW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR)
kernel.CreateEventW.restype = wintypes.HANDLE
kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
kernel.OpenProcess.restype = wintypes.HANDLE
kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
kernel.WaitForSingleObject.restype = wintypes.DWORD
kernel.SetEvent.argtypes = (wintypes.HANDLE,)
kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
EVENT = r'Local\TrafficMonitor.HomeAir.Show.v1'
TEXT, GRAY, TEAL, LIGHT, WHITE = '#173038', '#536873', '#006e64', '#e6f5f0', '#ffffff'
FONT = 'Microsoft YaHei UI'


def label(parent, text, size=10, color=TEXT, bold=False, **options):
    return tk.Label(parent, text=text, font=(FONT, size, 'bold' if bold else 'normal'), fg=color,
                    bg=parent['bg'], justify='left', anchor='w', bd=0, **options)


def button(parent, text, action, primary=False):
    return tk.Button(parent, command=action, text=text, font=(FONT, 10, 'bold' if primary else 'normal'),
                     fg=WHITE if primary else TEAL, bg=TEAL if primary else LIGHT, cursor='hand2',
                     activebackground='#00584e', activeforeground=WHITE, relief='flat', bd=0,
                     disabledforeground='#8eaca9', padx=14, pady=7)


def combo(parent, values, width):
    return ttk.Combobox(parent, state='readonly', font=(FONT, 10), values=values, width=width)


class Window:
    def __init__(self, root, event, parent, hidden):
        self.root, self.event, self.parent = root, event, parent
        self.visible = not hidden
        self.queue = queue.SimpleQueue()
        self.sequence = 0
        self.task = None
        self.client = None
        self.interval = 60
        self.next_poll = 0
        self.choices, self.values = {}, {}
        self.sources = {key: [] for key in METRICS}
        self.status = tk.StringVar()
        self.region = tk.StringVar(value=next(iter(REGIONS)))
        self.scale = max(1, root.winfo_fpixels('1i') / 96)
        self.scale = min(self.scale, max(1, (root.winfo_screenheight() - 90) / 525))
        root.tk.call('tk', 'scaling', self.scale * 96 / 72)
        root.title('米家环境  ·  TrafficMonitor')
        root.configure(bg=WHITE)
        root.resizable(False, False)
        root.protocol('WM_DELETE_WINDOW', self.close)
        root.option_add('*TCombobox*Listbox.font', (FONT, 10))
        root.bind('<Escape>', lambda event: self.close())
        ttk.Style().configure('TCombobox', padding=5)
        header = tk.Frame(root, bg=WHITE)
        header.pack(fill='x', padx=self.px(26), pady=(self.px(21), self.px(15)))
        label(header, '米家环境', 17, TEXT, True).pack(side='left')
        label(header, 'HomeAir  /  TrafficMonitor', 10, TEAL, True).pack(side='right')
        tk.Frame(root, bg='#dae6e5', height=1).pack(fill='x')
        self.body = tk.Frame(root, bg=WHITE, width=self.px(644), height=self.px(363))
        self.body.pack(padx=self.px(26), pady=self.px(16))
        self.body.pack_propagate(False)
        footer = tk.Frame(root, bg='#f3f7f7')
        footer.pack(fill='x')
        label(footer, '', 9, GRAY, textvariable=self.status, height=2, wraplength=self.px(638)).pack(
            fill='x', padx=self.px(26), pady=self.px(9))
        self.login_screen()
        if PROFILE.exists():
            try:
                self.client, self.choices, self.interval = load_profile()
                for key, item in self.choices.items():
                    self.sources[key] = [item]
                self.selector()
                self.read()
            except Exception:
                self.status.set('无法解密本机配置，请重新扫码并保存。')
        root.update_idletasks()
        left = (root.winfo_screenwidth() - root.winfo_reqwidth()) // 2
        top = (root.winfo_screenheight() - root.winfo_reqheight()) // 2
        root.geometry(f'+{max(0, left)}+{max(0, top)}')
        if not hidden:
            self.show()
        root.after(150, self.tick)

    def px(self, size):
        return round(self.scale * size)

    def clear(self):
        for child in self.body.winfo_children():
            child.destroy()
        self.buttons = []

    def login_screen(self):
        self.clear()
        left = tk.Frame(self.body, bg='#f3f7f7', width=self.px(274), height=self.px(326))
        left.pack(side='left')
        left.pack_propagate(False)
        self.code = tk.Canvas(left, bg=WHITE, width=self.px(250), height=self.px(250), highlightthickness=0)
        self.code.pack(pady=(self.px(12), self.px(10)))
        self.code.create_text(self.px(125), self.px(125), text='点击右侧「获取登录码」', fill=GRAY, font=(FONT, 10))
        label(left, '使用手机米家 App 扫码', 10, TEAL, True).pack(pady=self.px(4))
        side = tk.Frame(self.body, bg=WHITE, width=self.px(344))
        side.pack(side='right', fill='y', pady=self.px(20))
        side.pack_propagate(False)
        label(side, '连接你的米家', 14, TEXT, True).pack(anchor='w')
        label(side, '选择与手机米家 App 相同的服务地区。', 10, GRAY).pack(anchor='w', pady=self.px(8))
        self.servers = combo(side, list(REGIONS), 24)
        self.servers.configure(textvariable=self.region)
        self.servers.pack(fill='x', pady=self.px(3))
        self.get_code = button(side, '获取登录码', self.login, True)
        self.get_code.pack(fill='x', pady=self.px(12))
        label(side, '非官方接入  ·  mijiaAPI', 10, TEXT, True).pack(anchor='w', pady=(self.px(7), self.px(4)))
        label(side, '扫码建立米家会话，权限可能包括设备控制。插件只查询设备与环境数据，不执行控制。保存后，会话凭据由 Windows 为当前用户加密。',
              9, GRAY, wraplength=self.px(333)).pack(anchor='w')
        self.status.set('请只在自己的电脑上登录。无需提供账号密码，不要分享登录码或登录文件。')
        self.buttons.append(self.get_code)

    def draw_code(self, url):
        code = qrcode.QRCode(border=4)
        code.add_data(url)
        matrix = code.get_matrix()
        size = self.px(250)
        step = size // len(matrix)
        base = (size - step * len(matrix)) // 2
        self.code.delete('all')
        for row, cells in enumerate(matrix):
            for column, dark in enumerate(cells):
                if dark:
                    left, top = base + column * step, base + row * step
                    self.code.create_rectangle(left, top, left + step, top + step, fill='black', outline='')
        self.status.set('用米家 App 扫描左侧二维码，核对手机上的登录提示后再确认。约 2 分钟有效。')

    def login(self):
        self.servers.config(state='disabled')
        self.code.delete('all')
        region = REGIONS[self.region.get()]
        self.start('login', '正在向小米请求登录码…', lambda notify: Cloud(region).authorize(notify))

    def selector(self):
        self.clear()
        toolbar = tk.Frame(self.body, bg=WHITE)
        toolbar.pack(fill='x', pady=(0, self.px(12)))
        label(toolbar, '选择数据来源', 13, TEXT, True).pack(side='left')
        button(toolbar, '退出登录', self.logout).pack(side='right')
        scan = button(toolbar, '扫描设备', self.scan)
        scan.pack(side='right', padx=self.px(9))
        self.buttons.append(scan)
        self.boxes, self.previews = {}, {}
        for key, title in METRICS.items():
            line = tk.Frame(self.body, bg=WHITE)
            line.pack(fill='x', pady=self.px(6))
            label(line, title, 11, TEXT, True, width=8).pack(side='left')
            preview = label(line, self.values.get(key, '--'), 11, TEAL, True, width=13)
            preview.config(anchor='e')
            preview.pack(side='right')
            items = self.sources[key]
            names = [f"{index}. {item['label']}" for index, item in enumerate(items, 1)]
            box = combo(line, ['不显示' if items else '未找到可读属性', *names], 35)
            box.pack(side='left', expand=True, fill='x')
            saved = self.choices.get(key)
            index = next((pos for pos, item in enumerate(items, 1) if saved and identity(item) == identity(saved)), 0)
            if not self.choices and len(items) == 1:
                index = 1
            box.current(index)
            box.bind('<<ComboboxSelected>>', lambda event, display=preview: display.configure(text='--'))
            self.boxes[key], self.previews[key] = box, preview
        tk.Frame(self.body, bg='#dae6e5', height=1).pack(fill='x', pady=self.px(10))
        actions = tk.Frame(self.body, bg=WHITE)
        actions.pack(fill='x', pady=self.px(5))
        label(actions, '刷新间隔', 10, GRAY).pack(side='left')
        self.rate = combo(actions, [f'{interval} 秒' for interval in INTERVALS], 8)
        self.rate.current(INTERVALS.index(self.interval))
        self.rate.pack(side='left', padx=self.px(12))
        save = button(actions, '保存并读取', self.save, True)
        save.pack(side='right')
        refresh = button(actions, '立即刷新', self.read)
        refresh.pack(side='right', padx=self.px(9))
        self.buttons.extend([refresh, save])
        label(self.body, '保存后，在 TrafficMonitor 任务栏窗口右键 → 显示设置，勾选对应的米家项目。',
              9, GRAY).pack(anchor='w', pady=self.px(10))

    def scan(self):
        client = self.client
        self.start('scan', '正在查询家庭和设备列表…', lambda notify: discover(client, notify))

    def selected(self):
        return {key: self.sources[key][box.current() - 1] for key, box in self.boxes.items() if box.current() > 0}

    def save(self):
        choices = self.selected()
        if not choices:
            self.status.set('先选择至少一个可用的传感器。')
            return
        rate = INTERVALS[self.rate.current()]
        try:
            SNAPSHOT.unlink(missing_ok=True)
            save_profile(self.client, choices, rate)
        except OSError:
            self.status.set('无法保存本地加密配置，请检查 Windows 用户权限。')
            return
        self.choices, self.interval, self.values = choices, rate, {}
        self.read()

    def read(self):
        if not self.choices:
            self.status.set('请先选好设备，再点击「保存并读取」。')
            return
        client, choices = self.client, self.choices
        self.start('read', '正在读取已保存的传感器…', lambda notify: poll(client, choices))

    def logout(self):
        if not messagebox.askyesno('退出登录', '删除本机保存的米家会话、传感器选择和读数？\n不会删除米家设备。', parent=self.root):
            return
        try:
            PROFILE.unlink(missing_ok=True)
            SNAPSHOT.unlink(missing_ok=True)
        except OSError:
            self.status.set('本地文件删除失败，请检查用户权限。')
            return
        self.sequence += 1
        self.task, self.client = None, None
        self.choices, self.values = {}, {}
        self.sources = {key: [] for key in METRICS}
        self.login_screen()
        self.status.set('已移除本地会话。如需撤销云端登录，请在小米账号中管理登录设备。')

    def start(self, task, message, action):
        if self.task:
            return
        self.task = task
        self.sequence += 1
        serial = self.sequence
        self.began = time.monotonic()
        self.status.set(message)
        for control in self.buttons:
            control.config(state='disabled')
        def worker():
            try:
                result = action(lambda note: self.queue.put((serial, 'progress', note)))
                self.queue.put((serial, 'done', result))
            except Exception as error:
                self.queue.put((serial, 'error', failure_message(error)))
        threading.Thread(target=worker, daemon=True).start()

    def finish(self, kind, payload):
        if kind == 'progress':
            if self.task == 'login':
                self.draw_code(payload)
            else:
                self.status.set(payload)
            return
        task, self.task = self.task, None
        self.sequence += 1
        for control in self.buttons:
            control.config(state='normal')
        if task == 'login':
            self.code.delete('all')
            self.servers.config(state='readonly')
            if kind == 'done':
                self.client = payload
                self.selector()
                self.scan()
                return
            self.code.create_text(self.px(125), self.px(125), text='请重新获取登录码', fill=GRAY, font=(FONT, 10))
        if task == 'read':
            if kind == 'done':
                self.values, summary = payload
                details = summary.splitlines()
                message = details[0] + '   ·   已保存'
                absent = [line for line in details[1:] if '--' in line]
                if absent:
                    message = '；'.join(absent)
            else:
                self.values, summary, message = {}, '米家环境：' + payload, payload
            self.next_poll = time.monotonic() + self.interval
            try:
                publish(self.values, summary, self.interval)
            except OSError:
                message = '无法写入本地读数，请检查 Windows 用户权限。'
            selected = self.selected()
            for key, preview in self.previews.items():
                preview.config(text=self.values.get(key, '--') if selected.get(key) == self.choices.get(key) else '--')
            self.status.set(message)
        elif kind == 'error':
            self.status.set(payload)
        elif task == 'scan':
            self.sources, total, failed = payload
            for key, saved in self.choices.items():
                if not any(identity(item) == identity(saved) for item in self.sources[key]):
                    self.sources[key].append(saved)
            count = len({item['did'] for items in self.sources.values() for item in items})
            self.selector()
            message = f'已扫描 {total} 个设备，找到 {count} 个可选来源。'
            if failed:
                message += f'有 {failed} 项设备或规格请求未完成。'
            self.status.set(message + ('请选择并保存。' if count else '请核对米家地区、设备及网关。'))

    def tick(self):
        if kernel.WaitForSingleObject(self.event, 0) == 0:
            self.show()
        if self.parent and kernel.WaitForSingleObject(self.parent, 0) != 258:
            kernel.CloseHandle(self.parent)
            self.parent = None
            if not self.visible:
                self.root.destroy()
                return
        while not self.queue.empty():
            serial, kind, payload = self.queue.get_nowait()
            if serial == self.sequence:
                self.finish(kind, payload)
        if self.task and time.monotonic() - self.began > {'read': 28, 'scan': 180, 'login': 155}[self.task]:
            self.finish('error', '请求超时，请检查网络或重试。')
        if not self.task and self.choices and time.monotonic() >= self.next_poll:
            self.read()
        self.root.after(180 if self.visible else 700, self.tick)

    def show(self):
        self.visible = True
        self.root.deiconify()
        self.root.lift()
        self.root.attributes('-topmost', True)
        self.root.after(200, lambda: self.root.attributes('-topmost', False))
        if self.client and self.choices and not self.task and self.values:
            self.status.set('当前显示已保存的设备。要更换数据来源，请点击「扫描设备」。')

    def close(self):
        if self.parent and self.choices:
            self.visible = False
            self.root.withdraw()
        else:
            self.root.destroy()


def main():
    hidden = '--monitor' in sys.argv
    if hidden and not PROFILE.exists():
        return
    event = kernel.CreateEventW(None, False, False, EVENT)
    if not event:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == 183:
        if not hidden:
            kernel.SetEvent(event)
        kernel.CloseHandle(event)
        return
    parent = None
    if len(sys.argv) == 3 and sys.argv[1] in ('--monitor', '--settings'):
        parent = kernel.OpenProcess(0x100000, False, int(sys.argv[2]))
    if hidden and not parent:
        return
    ctypes.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    root.withdraw()
    Window(root, event, parent, hidden)
    root.mainloop()
    kernel.CloseHandle(event)


if __name__ == '__main__':
    main()
