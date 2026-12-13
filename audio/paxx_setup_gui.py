"""Desktop interface for the U1 Audio installer."""
from concurrent.futures import ThreadPoolExecutor
import base64
import hashlib
import ipaddress
import json
import os
from pathlib import Path
from queue import Queue
import socket
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk
import urllib.request
import webbrowser

import paramiko
from zeroconf import IPVersion, ServiceBrowser, Zeroconf


SERVICES = ['_snapmaker._tcp.local.', '_moonraker._tcp.local.', '_klipper._tcp.local.']


def discover():
    found = {}

    def service(zeroconf, service_type, name, state_change):
        if state_change.name == 'Removed':
            return
        info = zeroconf.get_service_info(service_type, name, timeout=700)
        if not info:
            return
        addresses = info.parsed_addresses(IPVersion.V4Only)
        if not addresses and b'ip' in info.properties:
            addresses = [info.properties[b'ip'].decode(errors='replace')]
        for address in addresses:
            try:
                ipaddress.IPv4Address(address)
            except ValueError:
                continue
            found.setdefault(address, name.removesuffix('.' + service_type).rstrip('.'))

    with Zeroconf(ip_version=IPVersion.V4Only) as zeroconf:
        browser = ServiceBrowser(zeroconf, SERVICES, handlers=[service])
        time.sleep(2.5)
        browser.cancel()
    if found:
        return found
    # Same fallback as SnapScreen: probe Moonraker on the active local /24.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
        route.connect(('192.0.2.1', 9))
        local = route.getsockname()[0]
    network = ipaddress.IPv4Network(local + '/24', strict=False)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def probe(ip):
        if str(ip) == local:
            return None
        try:
            with opener.open(f'http://{ip}:7125/server/info', timeout=.45) as response:
                info = json.loads(response.read(16384))['result']
            if 'klippy_state' in info:
                return str(ip), 'Moonraker printer'
        except (OSError, ValueError, KeyError, TypeError):
            return None

    with ThreadPoolExecutor(max_workers=24) as pool:
        return dict(row for row in pool.map(probe, network.hosts()) if row)


class Setup:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title('U1 Audio • SSH Setup')
        icon = Path(__file__).with_name('paxx-speaker.ico')
        if icon.is_file() and sys.platform == 'win32':
            self.root.iconbitmap(default=str(icon))
        elif (png := icon.with_suffix('.png')).is_file():
            self.icon = tk.PhotoImage(file=png)
            self.root.iconphoto(True, self.icon)
        self.root.geometry('560x445')
        self.root.minsize(500, 420)
        self.root.configure(bg='#101923')
        self.events = Queue()
        self.devices = {}
        self.address = tk.StringVar()
        self.password = tk.StringVar(value='snapmaker')
        self.status = tk.StringVar(value='Choose a printer or enter its IPv4 address.')
        style = ttk.Style(self.root)
        style.theme_use('clam')
        style.configure('TFrame', background='#101923')
        style.configure('TLabel', background='#101923', foreground='#eaf1f8')
        style.configure('TButton', padding=8)
        style.configure('Accent.TButton', background='#2e77ae', foreground='white')
        frame = ttk.Frame(self.root, padding=24)
        frame.pack(fill='both', expand=True)
        frame.columnconfigure(0, weight=1)
        ttk.Label(frame, text='U1 Audio', font=('Segoe UI', 22, 'bold')).grid(sticky='w')
        ttk.Label(frame, text='Select your Snapmaker U1 with root SSH enabled').grid(sticky='w', pady=(0, 16))
        ttk.Label(frame, text='Printer on your network').grid(sticky='w')
        self.list = ttk.Combobox(frame, state='readonly')
        self.list.grid(row=3, column=0, sticky='ew', pady=(5, 10))
        self.list.bind('<<ComboboxSelected>>', lambda _: self.address.set(self.devices[self.list.get()]))
        self.scan_button = ttk.Button(frame, text='Search again', command=self.scan)
        self.scan_button.grid(row=3, column=1, padx=(8, 0), pady=(5, 10))
        ttk.Label(frame, text='Printer IPv4 address').grid(row=4, column=0, sticky='w')
        ttk.Entry(frame, textvariable=self.address).grid(row=5, column=0, columnspan=2, sticky='ew', pady=(4, 9))
        ttk.Label(frame, text='Printer root password').grid(row=6, column=0, sticky='w')
        ttk.Entry(frame, textvariable=self.password, show='*').grid(row=7, column=0, columnspan=2, sticky='ew', pady=(4, 10))
        self.install = ttk.Button(frame, text='Install or update', style='Accent.TButton',
                                  command=lambda: self.run('install'))
        self.install.grid(row=8, column=0, sticky='ew')
        self.remove = ttk.Button(frame, text='Remove', command=lambda: self.run('remove'))
        self.remove.grid(row=8, column=1, sticky='ew', padx=(8, 0))
        ttk.Label(frame, textvariable=self.status, wraplength=470).grid(
            row=9, column=0, columnspan=2, sticky='w', pady=(14, 0))
        self.root.after(80, self.poll)
        if '--smoke-test' not in sys.argv:
            self.root.after(100, self.scan)

    def poll(self):
        while not self.events.empty():
            self.events.get_nowait()()
        self.root.after(80, self.poll)

    def scan(self):
        self.scan_button.state(['disabled'])
        self.status.set('Looking for printers on the local network…')

        def worker():
            try:
                result = discover()
            except OSError:
                result = {}
            self.events.put(lambda: self.show_devices(result))

        threading.Thread(target=worker, daemon=True).start()

    def show_devices(self, result):
        self.devices = {f'{name}  ·  {ip}': ip for ip, name in result.items()}
        self.list['values'] = list(self.devices)
        if len(self.devices) == 1 and not self.address.get():
            self.list.current(0)
            self.address.set(next(iter(self.devices.values())))
        self.scan_button.state(['!disabled'])
        self.status.set(f'{len(result)} printer(s) found. Choose one or enter its address.')

    def run(self, action):
        try:
            ip = str(ipaddress.IPv4Address(self.address.get().strip()))
        except ValueError:
            messagebox.showerror('U1 Audio', 'Choose a printer or enter its IPv4 address.')
            return
        password = self.password.get()
        self.password.set('')
        self.status.set('Connecting to the printer…')
        for button in (self.install, self.remove):
            button.state(['disabled'])
        threading.Thread(target=self.transfer, args=(ip, password, action), daemon=True).start()

    def transfer(self, ip, password, action):
        if sys.platform == 'win32':
            config = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'U1 Audio'
        else:
            config = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'u1-audio'
        known = config / 'known_hosts'
        parent = self

        class HostKeyPolicy(paramiko.MissingHostKeyPolicy):
            def missing_host_key(self, client, hostname, key):
                fingerprint = base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip('=')
                answer = Queue()
                parent.events.put(lambda: answer.put(messagebox.askyesno(
                    'Verify printer identity',
                    f'{hostname}\n{key.get_name()} SHA256:{fingerprint}\n\n'
                    'Does this match your printer’s SSH host key?')))
                if not answer.get():
                    raise paramiko.SSHException('Printer host key was not confirmed.')
                client.get_host_keys().add(hostname, key.get_name(), key)
                client.save_host_keys(str(known))

        try:
            config.mkdir(mode=0o700, parents=True, exist_ok=True)
            with paramiko.SSHClient() as client:
                if known.exists():
                    client.load_host_keys(str(known))
                client.set_missing_host_key_policy(HostKeyPolicy())
                client.connect(ip, username='root', password=password, timeout=7,
                               auth_timeout=8, banner_timeout=8, allow_agent=False, look_for_keys=False)
                channel = client.get_transport().open_session(timeout=8)
                channel.settimeout(35)
                channel.set_combine_stderr(True)
                channel.exec_command('/bin/sh')
                script = Path(__file__).with_name('setup.sh').read_bytes()
                channel.sendall(script.replace(b'@ACTION@', action.encode()))
                channel.shutdown_write()
                output = channel.makefile('rb').read().decode(errors='replace').strip()
                if channel.recv_exit_status() != 0:
                    raise RuntimeError(output or 'Printer setup failed.')
            self.events.put(lambda: self.finished(output, ip if action == 'install' else None))
        except (OSError, RuntimeError, paramiko.SSHException) as error:
            detail = str(error)
            self.events.put(lambda: self.finished(detail, error=True))

    def finished(self, detail, ip=None, error=False):
        for button in (self.install, self.remove):
            button.state(['!disabled'])
        self.status.set(detail.splitlines()[-1] if detail else 'Done.')
        if error:
            messagebox.showerror('U1 Audio', detail, parent=self.root)
        elif ip:
            webbrowser.open(f'http://{ip}:8766/')


if __name__ == '__main__':
    app = Setup()
    if sys.argv[1:] == ['--smoke-test']:
        try:
            app.root.update()
            assert app.root.winfo_ismapped()
            assert app.password.get() == 'snapmaker'
            assert b'@ACTION@' in Path(__file__).with_name('setup.sh').read_bytes()
            print('Installer window and bundled setup payload verified.')
        finally:
            app.root.destroy()
    else:
        app.root.mainloop()
