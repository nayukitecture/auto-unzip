import os
import sys
import json
import shutil
import zipfile
import threading
import time
import tkinter as tk
from tkinter import ttk, filedialog
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(SCRIPT_DIR, "config.json")
DEFAULT_WATCH_FOLDER = os.path.expanduser("~/Downloads")


def load_config():
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {}


def save_config(data):
    with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


class ZipHandler(FileSystemEventHandler):
    """ZIPファイルの作成を検知するハンドラー"""

    def __init__(self, app):
        self.app = app

    def on_created(self, event):
        if not event.is_directory and event.src_path.lower().endswith('.zip'):
            time.sleep(2)
            self.app.add_to_queue(event.src_path)

    def on_moved(self, event):
        if not event.is_directory and event.dest_path.lower().endswith('.zip'):
            time.sleep(1)
            self.app.add_to_queue(event.dest_path)

    def on_modified(self, event):
        if not event.is_directory and event.src_path.lower().endswith('.zip'):
            time.sleep(1)
            self.app.add_to_queue(event.src_path)


class ZipExtractorApp:
    def __init__(self, root):
        self.root = root
        self.root.title("ZIP自動展開ツール")
        self.root.geometry("450x380")
        self.root.resizable(False, False)

        self.is_running = False
        self.observer = None
        self.extract_queue = []
        self.processing_files = set()
        self.queue_lock = threading.Lock()

        config = load_config()
        self.watch_folder = config.get("watch_folder", DEFAULT_WATCH_FOLDER)
        self.archive_folder = os.path.join(SCRIPT_DIR, "origin")

        self.setup_ui()
        # 起動時に自動で監視開始
        self.root.after(300, self.start_monitoring)

    def setup_ui(self):
        main_frame = ttk.Frame(self.root, padding="20")
        main_frame.pack(fill=tk.BOTH, expand=True)

        # ステータス表示
        self.status_var = tk.StringVar(value="停止中")
        status_frame = ttk.LabelFrame(main_frame, text="ステータス", padding="10")
        status_frame.pack(fill=tk.X, pady=(0, 15))

        self.status_label = ttk.Label(status_frame, textvariable=self.status_var,
                                       font=("", 14, "bold"))
        self.status_label.pack()

        # 展開先オプション
        option_frame = ttk.LabelFrame(main_frame, text="展開先オプション", padding="10")
        option_frame.pack(fill=tk.X, pady=(0, 15))

        self.extract_mode = tk.StringVar(value="named_folder")
        ttk.Radiobutton(option_frame, text="同名フォルダを作成し、その中に展開",
                        variable=self.extract_mode, value="named_folder").pack(anchor=tk.W)
        ttk.Radiobutton(option_frame, text="中身をそのまま展開",
                        variable=self.extract_mode, value="same_folder").pack(anchor=tk.W)

        # 監視フォルダ表示＋変更ボタン
        folder_frame = ttk.LabelFrame(main_frame, text="監視フォルダ", padding="10")
        folder_frame.pack(fill=tk.X, pady=(0, 15))

        folder_row = ttk.Frame(folder_frame)
        folder_row.pack(fill=tk.X)
        self.folder_label = ttk.Label(folder_row, text=self.watch_folder, wraplength=320)
        self.folder_label.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(folder_row, text="変更", command=self.change_folder).pack(side=tk.RIGHT)

        # 起動/停止ボタン
        self.toggle_btn = ttk.Button(main_frame, text="起動",
                                      command=self.toggle_monitoring)
        self.toggle_btn.pack(pady=10, ipadx=20, ipady=10)

        # ログ表示
        log_frame = ttk.LabelFrame(main_frame, text="ログ", padding="5")
        log_frame.pack(fill=tk.BOTH, expand=True)

        self.log_text = tk.Text(log_frame, height=5, state=tk.DISABLED)
        self.log_text.pack(fill=tk.BOTH, expand=True)

        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)

    def change_folder(self):
        """監視フォルダを変更"""
        new_folder = filedialog.askdirectory(initialdir=self.watch_folder)
        if not new_folder:
            return
        was_running = self.is_running
        if was_running:
            self.stop_monitoring()
        self.watch_folder = new_folder
        self.folder_label.config(text=new_folder)
        save_config({"watch_folder": new_folder})
        self.log(f"監視フォルダを変更: {new_folder}")
        if was_running:
            self.start_monitoring()

    def log(self, message):
        self.log_text.config(state=tk.NORMAL)
        self.log_text.insert(tk.END, f"{time.strftime('%H:%M:%S')} {message}\n")
        self.log_text.see(tk.END)
        self.log_text.config(state=tk.DISABLED)

    def toggle_monitoring(self):
        if self.is_running:
            self.stop_monitoring()
        else:
            self.start_monitoring()

    def start_monitoring(self):
        os.makedirs(self.archive_folder, exist_ok=True)

        self.process_existing_zips()

        self.observer = Observer()
        handler = ZipHandler(self)
        self.observer.schedule(handler, self.watch_folder, recursive=False)
        self.observer.start()

        self.is_running = True
        self.status_var.set("起動中")
        self.status_label.config(foreground="green")
        self.toggle_btn.config(text="停止")
        self.log("監視を開始しました")

        self.queue_thread = threading.Thread(target=self.process_queue, daemon=True)
        self.queue_thread.start()

    def stop_monitoring(self):
        if self.observer:
            self.observer.stop()
            self.observer.join()
            self.observer = None

        self.is_running = False
        self.status_var.set("停止中")
        self.status_label.config(foreground="red")
        self.toggle_btn.config(text="起動")
        self.log("監視を停止しました")

    def process_existing_zips(self):
        for filename in os.listdir(self.watch_folder):
            if filename.lower().endswith('.zip'):
                filepath = os.path.join(self.watch_folder, filename)
                self.add_to_queue(filepath)

    def add_to_queue(self, filepath):
        with self.queue_lock:
            if filepath not in self.extract_queue and filepath not in self.processing_files:
                self.extract_queue.append(filepath)
                self.processing_files.add(filepath)

    def process_queue(self):
        while self.is_running:
            filepath = None
            with self.queue_lock:
                if self.extract_queue:
                    filepath = self.extract_queue.pop(0)

            if filepath:
                self.root.after(0, lambda p=filepath: self.extract_zip(p))
                time.sleep(0.5)
            else:
                time.sleep(0.5)

    def extract_zip(self, filepath):
        if not os.path.exists(filepath):
            with self.queue_lock:
                self.processing_files.discard(filepath)
            return

        filename = os.path.basename(filepath)

        try:
            if self.extract_mode.get() == "named_folder":
                folder_name = os.path.splitext(filename)[0]
                extract_path = os.path.join(self.watch_folder, folder_name)
                os.makedirs(extract_path, exist_ok=True)
            else:
                extract_path = self.watch_folder

            with zipfile.ZipFile(filepath, 'r') as zip_ref:
                zip_ref.extractall(extract_path)

            self.log(f"展開完了: {filename}")

            # archiveフォルダに移動
            archive_path = os.path.join(self.archive_folder, filename)
            if os.path.exists(archive_path):
                base, ext = os.path.splitext(filename)
                counter = 1
                while os.path.exists(archive_path):
                    archive_path = os.path.join(self.archive_folder, f"{base}_{counter}{ext}")
                    counter += 1

            shutil.move(filepath, archive_path)
            self.log(f"アーカイブに移動: {os.path.basename(archive_path)}")

        except zipfile.BadZipFile:
            self.log(f"エラー: 無効なZIPファイル - {filename}")
        except Exception as e:
            self.log(f"エラー: {filename} - {str(e)}")
        finally:
            with self.queue_lock:
                self.processing_files.discard(filepath)

    def on_closing(self):
        if self.is_running:
            self.stop_monitoring()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = ZipExtractorApp(root)
    root.mainloop()
