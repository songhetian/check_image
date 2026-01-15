#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
实时桌面监控工具 - 增强型
功能：
1. 多任务实时桌面监测（图片存在或消失触发）
2. 持续告警机制，直到脚本执行完毕
3. 支持多步骤动作脚本（点击、等待、动态等待、按键、音效）
4. 智能联想输入的脚本编辑器
5. 内存级图片匹配优化
"""

import os
import sys
import json
import time
import threading
from datetime import datetime
import cv2 as cv
import numpy as np
from PIL import Image, ImageTk
import pyautogui
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from ttkthemes import ThemedTk
import pystray
from pystray import MenuItem as item
import pygame


class DesktopMonitor:
    def __init__(self):
        # 初始化配置
        self.config_file = "config.json"
        self.default_config = {
            "tasks": [],
            "detection_interval": 1000,
            "global_alert_sound": "",
        }
        self.config = self.load_config()

        # 状态变量
        self.is_monitoring = False
        self.is_playing_sound = False
        self.monitor_thread = None
        self.image_cache = {}      
        self.task_states = {}      
        self.last_trigger_times = {} 
        self.active_scripts = set() # 正在运行脚本的任务

        # 初始化音效引擎
        try:
            pygame.mixer.init()
        except:
            pass

        self.init_gui()

    def load_config(self):
        """加载配置文件"""
        if os.path.exists(self.config_file):
            try:
                with open(self.config_file, "r", encoding="utf-8") as f:
                    config = json.load(f)
                    config.setdefault("tasks", [])
                    config.setdefault("detection_interval", 1000)
                    config.setdefault("global_alert_sound", "")
                    return config
            except Exception as e:
                print(f"加载配置出错: {e}")
        return self.default_config.copy()

    def save_config(self):
        """保存配置文件"""
        try:
            with open(self.config_file, "w", encoding="utf-8") as f:
                json.dump(self.config, f, ensure_ascii=False, indent=4)
        except Exception as e:
            print(f"保存配置出错: {e}")

    def init_gui(self):
        """初始化图形界面"""
        self.root = ThemedTk(theme="arc")
        self.root.title("实时桌面监控工具")
        self.root.geometry("600x700")
        self.root.resizable(True, True)

        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        self.create_config_tab()
        self.create_monitor_tab()
        self.create_log_tab()

        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)
        self.update_ui_from_config()

    def create_config_tab(self):
        """创建任务配置页"""
        self.config_frame = ttk.Frame(self.notebook)
        self.notebook.add(self.config_frame, text="任务配置")

        # 列表展示
        list_group = ttk.LabelFrame(self.config_frame, text="监控任务列表", padding=10)
        list_group.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)

        columns = ("name", "condition", "path", "enabled")
        self.task_tree = ttk.Treeview(list_group, columns=columns, show="headings")
        self.task_tree.heading("name", text="任务名称")
        self.task_tree.heading("condition", text="触发条件")
        self.task_tree.heading("path", text="图片路径")
        self.task_tree.heading("enabled", text="启用")
        
        for col in columns: self.task_tree.column(col, width=100)
        self.task_tree.pack(fill=tk.BOTH, expand=True, side=tk.LEFT)

        scrollbar = ttk.Scrollbar(list_group, orient=tk.VERTICAL, command=self.task_tree.yview)
        self.task_tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        btn_frame = ttk.Frame(self.config_frame)
        btn_frame.pack(fill=tk.X, padx=10, pady=5)
        ttk.Button(btn_frame, text="添加任务", command=self.add_task_dialog).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="编辑任务", command=self.edit_task_dialog).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="删除任务", command=self.delete_task).pack(side=tk.LEFT, padx=5)

        # 全局配置
        global_group = ttk.LabelFrame(self.config_frame, text="全局设置", padding=10)
        global_group.pack(fill=tk.X, padx=10, pady=5)

        ttk.Label(global_group, text="检测间隔(ms):").grid(row=0, column=0, sticky=tk.W)
        self.interval_var = tk.StringVar(value="1000")
        ttk.Entry(global_group, textvariable=self.interval_var, width=10).grid(row=0, column=1, padx=5, sticky=tk.W)

        ttk.Label(global_group, text="全局报警音:").grid(row=1, column=0, sticky=tk.W)
        self.global_sound_var = tk.StringVar()
        ttk.Entry(global_group, textvariable=self.global_sound_var, width=40).grid(row=1, column=1, padx=5)
        ttk.Button(global_group, text="浏览", command=self.browse_global_sound).grid(row=1, column=2)

        ttk.Button(self.config_frame, text="保存所有配置", command=self.save_settings).pack(pady=10)

    def task_editor_dialog(self, title, task_data=None, task_idx=None):
        """任务编辑器"""
        dialog = tk.Toplevel(self.root)
        dialog.title(title)
        dialog.geometry("950x700")
        dialog.transient(self.root)
        dialog.grab_set()

        cond_map = {"exists": "图片存在时触发", "not_exists": "图片消失时触发"}
        inv_cond_map = {v: k for k, v in cond_map.items()}

        # 确保 task_data 不为 None
        data = task_data if task_data else {}
        name_var = tk.StringVar(value=data.get("name", f"任务_{len(self.config['tasks'])+1}"))
        path_var = tk.StringVar(value=data.get("image_path", ""))
        cond_var = tk.StringVar(value=cond_map.get(data.get("condition", "exists"), "图片存在时触发"))
        enable_var = tk.BooleanVar(value=data.get("enabled", True))
        thresh_var = tk.StringVar(value=str(data.get("threshold", 0.8)))
        sound_var = tk.StringVar(value=data.get("sound_path", ""))
        cool_var = tk.StringVar(value=str(data.get("cooldown", 5)))

        main_content = ttk.Frame(dialog, padding=20)
        main_content.pack(fill=tk.BOTH, expand=True)
        
        left_pane = ttk.Frame(main_content)
        left_pane.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        
        right_pane = ttk.LabelFrame(main_content, text="指令说明 (可复制)", padding=10)
        right_pane.pack(side=tk.RIGHT, fill=tk.Y, padx=(20, 0))

        ref_text = tk.Text(right_pane, width=35, height=25, font=("Consolas", 9), bg="#f8f9fa")
        ref_text.insert(tk.END, "click             # 点当前图\nwait 1.5          # 等1.5秒\nkey enter         # 按回车\nsound             # 播提醒音\nwait_until a.png 10 # 等图出现\n# 注释行不执行")
        ref_text.config(state=tk.DISABLED); ref_text.pack(fill=tk.BOTH)

        row = 0
        ttk.Label(left_pane, text="任务名称:").grid(row=row, column=0, sticky=tk.W)
        ttk.Entry(left_pane, textvariable=name_var, width=50).grid(row=row, column=1, pady=5)
        
        row += 1
        ttk.Label(left_pane, text="图片路径:").grid(row=row, column=0, sticky=tk.W)
        ttk.Entry(left_pane, textvariable=path_var, width=50).grid(row=row, column=1, pady=5)
        ttk.Button(left_pane, text="...", command=lambda: path_var.set(filedialog.askopenfilename())).grid(row=row, column=2)

        row += 1
        ttk.Label(left_pane, text="触发条件:").grid(row=row, column=0, sticky=tk.W)
        ttk.Combobox(left_pane, textvariable=cond_var, values=list(cond_map.values()), state="readonly", width=30).grid(row=row, column=1, pady=5)

        row += 1
        ttk.Label(left_pane, text="动作脚本:").grid(row=row, column=0, sticky=tk.NW)
        script_text = tk.Text(left_pane, width=55, height=12, font=("Consolas", 10), undo=True)
        script_text.grid(row=row, column=1, pady=5)
        if data and "action_script" in data: script_text.insert(tk.END, data["action_script"])

        suggestion_list = tk.Listbox(dialog, height=5, font=("Consolas", 10), exportselection=False, background="#fff9c4")
        commands = ["click", "wait", "wait_until", "key", "sound", "enter", "escape", "f5"]

        def show_suggestions(event):
            if event.keysym in ["Up", "Down", "Return", "Escape", "Tab"]: return
            cursor_pos = script_text.index(tk.INSERT)
            line_content = script_text.get(f"{cursor_pos} linestart", cursor_pos)
            typed = line_content.split()[-1].lower() if line_content.strip() else ""
            if not typed or typed.startswith("#"):
                suggestion_list.place_forget(); return
            matches = [c for c in commands if c.startswith(typed)]
            if matches:
                suggestion_list.delete(0, tk.END)
                for m in matches: suggestion_list.insert(tk.END, m)
                suggestion_list.selection_set(0); suggestion_list.activate(0)
                bbox = script_text.bbox(tk.INSERT)
                if bbox: suggestion_list.place(x=bbox[0]+left_pane.winfo_x()+script_text.winfo_x(), y=bbox[1]+left_pane.winfo_y()+script_text.winfo_y()+25)
            else: suggestion_list.place_forget()

        def handle_key(event):
            if not suggestion_list.winfo_viewable(): return
            if event.keysym == "Down":
                curr = suggestion_list.curselection()
                if curr and curr[0] < suggestion_list.size()-1:
                    suggestion_list.selection_clear(curr[0]); suggestion_list.selection_set(curr[0]+1); suggestion_list.activate(curr[0]+1)
                return "break"
            elif event.keysym == "Up":
                curr = suggestion_list.curselection()
                if curr and curr[0] > 0:
                    suggestion_list.selection_clear(curr[0]); suggestion_list.selection_set(curr[0]-1); suggestion_list.activate(curr[0]-1)
                return "break"
            elif event.keysym in ["Return", "Tab"]:
                insert_selection(); return "break"
            elif event.keysym == "Escape":
                suggestion_list.place_forget(); return "break"

        def insert_selection():
            if not suggestion_list.curselection(): return
            selected = suggestion_list.get(tk.ACTIVE)
            cursor_pos = script_text.index(tk.INSERT)
            line_start = script_text.index(f"{cursor_pos} linestart")
            current_line = script_text.get(line_start, cursor_pos)
            word_start_idx = len(current_line)
            while word_start_idx > 0 and current_line[word_start_idx-1] not in [" ", "\t"]: word_start_idx -= 1
            script_text.delete(f"{cursor_pos} - {len(current_line)-word_start_idx} chars", cursor_pos)
            script_text.insert(tk.INSERT, selected + " "); suggestion_list.place_forget()

        script_text.bind("<KeyRelease>", show_suggestions)
        script_text.bind("<KeyPress-Up>", handle_key); script_text.bind("<KeyPress-Down>", handle_key)
        script_text.bind("<KeyPress-Return>", handle_key); script_text.bind("<KeyPress-Tab>", handle_key)

        row += 1
        ttk.Label(left_pane, text="独立音效:").grid(row=row, column=0, sticky=tk.W)
        ttk.Entry(left_pane, textvariable=sound_var, width=50).grid(row=row, column=1, pady=5)
        ttk.Button(left_pane, text="...", command=lambda: sound_var.set(filedialog.askopenfilename())).grid(row=row, column=2)

        row += 1
        ttk.Label(left_pane, text="触发冷却(s):").grid(row=row, column=0, sticky=tk.W)
        ttk.Entry(left_pane, textvariable=cool_var, width=15).grid(row=row, column=1, sticky=tk.W)

        def save_task():
            new_task = {
                "name": name_var.get(), "image_path": path_var.get(),
                "condition": inv_cond_map.get(cond_var.get(), "exists"),
                "enabled": enable_var.get(), "threshold": float(thresh_var.get()),
                "sound_path": sound_var.get(), "cooldown": int(cool_var.get()),
                "action_script": script_text.get(1.0, tk.END).strip()
            }
            if task_idx is not None: self.config["tasks"][task_idx] = new_task
            else: self.config["tasks"].append(new_task)
            self.update_task_list(); dialog.destroy()

        ttk.Button(left_pane, text="保存任务", command=save_task).grid(row=row+2, column=1, pady=15)

    def execute_task_actions(self, task, target_pos):
        """核心动作执行器"""
        task_name = task.get("name")
        default_sound = task.get("sound_path") or self.config.get("global_alert_sound")
        has_played_done = False
        current_pos = target_pos
        
        try:
            script = task.get("action_script", "")
            for line in script.split("\n"):
                if not self.is_monitoring: break
                line = line.strip()
                if not line or line.startswith("#"): continue
                parts = line.split(maxsplit=1)
                cmd = parts[0].lower()
                
                if cmd == "click":
                    if len(parts) > 1 and "," in parts[1]:
                        x, y = map(int, parts[1].split(","))
                        pyautogui.click(x, y)
                    elif current_pos:
                        pyautogui.click(current_pos[0], current_pos[1])
                elif cmd == "wait":
                    duration = float(parts[1])
                    end_time = time.time() + duration
                    while time.time() < end_time:
                        if not self.is_monitoring: break
                        time.sleep(min(0.1, duration))
                elif cmd == "wait_until":
                    sub = parts[1].split()
                    timeout = float(sub[1]) if len(sub) > 1 else 10.0
                    start = time.time()
                    while time.time() - start < timeout:
                        if not self.is_monitoring: break
                        success, pos = self.detect_with_cache(cv.cvtColor(np.array(pyautogui.screenshot()), cv.COLOR_RGB2BGR), sub[0], task.get("threshold", 0.8))
                        if success: current_pos = pos; break
                        time.sleep(0.3)
                elif cmd == "key": pyautogui.press(parts[1])
                elif cmd == "sound":
                    snd = parts[1] if len(parts) > 1 else default_sound
                    if snd and os.path.exists(snd): self.play_sound(snd, loop=False); has_played_done = True
        except Exception as e: self.log_message(f"脚本执行错误: {e}")
        finally:
            if not has_played_done: self.stop_sound()
            self.active_scripts.discard(task_name)
            self.log_message(f"任务 [{task_name}] 执行完毕")

    def play_sound(self, sound_path, loop=False):
        """播放音效"""
        try:
            if not pygame.mixer.get_init(): pygame.mixer.init()
            pygame.mixer.music.stop()
            pygame.mixer.music.load(sound_path)
            pygame.mixer.music.play(-1 if loop else 0)
            self.is_playing_sound = True
        except: self.is_playing_sound = False

    def stop_sound(self):
        """停止音效"""
        try:
            if pygame.mixer.get_init(): pygame.mixer.music.stop()
            self.is_playing_sound = False
        except: pass

    def monitor_loop(self):
        """监控循环"""
        while self.is_monitoring:
            try:
                screenshot = cv.cvtColor(np.array(pyautogui.screenshot()), cv.COLOR_RGB2BGR)
                for task in self.config.get("tasks", []):
                    name = task.get("name")
                    if not task.get("enabled", True) or name in self.active_scripts: continue
                    found, pos = self.detect_with_cache(screenshot, task.get("image_path"), task.get("threshold", 0.8))
                    
                    last = self.task_states.get(name)
                    self.task_states[name] = found
                    cond = task.get("condition", "exists")
                    
                    if (cond == "exists" and found and last is False) or (cond == "not_exists" and not found and last is True) or (last is None and ((cond=="exists" and found) or (cond=="not_exists" and not found))):
                        # Cooldown check
                        now = time.time()
                        last_trigger = self.last_trigger_times.get(name, 0)
                        cooldown = task.get("cooldown", 5)
                        if now - last_trigger < cooldown:
                            continue
                        self.last_trigger_times[name] = now

                        self.log_message(f"任务 [{name}] 触发，开始告警")
                        self.active_scripts.add(name)
                        snd = task.get("sound_path") or self.config.get("global_alert_sound")
                        if snd and os.path.exists(snd): self.play_sound(snd, loop=True)
                        threading.Thread(target=self.execute_task_actions, args=(task, pos), daemon=True).start()
                time.sleep(int(self.config.get("detection_interval", 1000))/1000)
            except Exception as e: self.log_message(f"监控异常: {e}"); time.sleep(1)

    def detect_with_cache(self, screen, path, threshold):
        """检测函数"""
        try:
            target = self.image_cache.get(path)
            if target is None:
                # target = cv.imread(path)
                # Optimization: Use imdecode for Chinese path support
                target = cv.imdecode(np.fromfile(path, dtype=np.uint8), cv.IMREAD_COLOR)
                if target is not None: self.image_cache[path] = target
                else: return False, None
            res = cv.matchTemplate(screen, target, cv.TM_CCOEFF_NORMED)
            _, val, _, loc = cv.minMaxLoc(res)
            if val >= threshold:
                h, w = target.shape[:2]
                return True, (loc[0]+w//2, loc[1]+h//2)
            return False, None
        except: return False, None

    def create_monitor_tab(self):
        """创建监控标签页"""
        self.monitor_frame = ttk.Frame(self.notebook)
        self.notebook.add(self.monitor_frame, text="监控控制")
        f = ttk.Frame(self.monitor_frame); f.pack(pady=20)
        self.start_btn = ttk.Button(f, text="开始监控", command=self.start_monitoring)
        self.start_btn.pack(side=tk.LEFT, padx=10)
        self.stop_btn = ttk.Button(f, text="停止监控", command=self.stop_monitoring, state=tk.DISABLED)
        self.stop_btn.pack(side=tk.LEFT, padx=10)
        ttk.Button(f, text="测试检测", command=self.test_detection).pack(side=tk.LEFT, padx=10)
        s = ttk.LabelFrame(self.monitor_frame, text="状态信息", padding=10)
        s.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        self.status_var = tk.StringVar(value="准备就绪")
        ttk.Label(s, textvariable=self.status_var, font=("Arial", 12)).pack(anchor=tk.W)
        self.log_text = tk.Text(s, height=15, state=tk.DISABLED)
        self.log_text.pack(fill=tk.BOTH, expand=True, pady=5)

    def create_log_tab(self):
        self.log_frame = ttk.Frame(self.notebook)
        self.notebook.add(self.log_frame, text="详细日志")
        self.detail_log_text = tk.Text(self.log_frame, state=tk.DISABLED)
        self.detail_log_text.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        ttk.Button(self.log_frame, text="清空日志", command=self.clear_logs).pack(pady=5)

    def update_ui_from_config(self):
        self.interval_var.set(str(self.config.get("detection_interval", 1000)))
        self.global_sound_var.set(self.config.get("global_alert_sound", ""))
        self.update_task_list()

    def update_task_list(self):
        for i in self.task_tree.get_children(): self.task_tree.delete(i)
        for t in self.config.get("tasks", []):
            self.task_tree.insert("", tk.END, values=(t["name"], "存在" if t["condition"]=="exists" else "消失", t["image_path"], "是" if t["enabled"] else "否"))

    def browse_global_sound(self):
        p = filedialog.askopenfilename(); 
        if p: self.global_sound_var.set(p)

    def add_task_dialog(self): self.task_editor_dialog("添加任务")
    def edit_task_dialog(self):
        s = self.task_tree.selection()
        if s: 
            idx = self.task_tree.index(s[0])
            self.task_editor_dialog("编辑任务", self.config["tasks"][idx], idx)

    def delete_task(self):
        s = self.task_tree.selection()
        if s and messagebox.askyesno("确认", "删除任务？"):
            del self.config["tasks"][self.task_tree.index(s[0])]; self.update_task_list()

    def save_settings(self):
        self.config["detection_interval"] = int(self.interval_var.get())
        self.config["global_alert_sound"] = self.global_sound_var.get()
        self.save_config(); messagebox.showinfo("成功", "保存成功")

    def log_message(self, m):
        t = datetime.now().strftime("%H:%M:%S"); e = f"[{t}] {m}\n"
        print(e.strip())
        for txt in [self.log_text, self.detail_log_text]:
            try:
                if txt.winfo_exists():
                    txt.config(state=tk.NORMAL); txt.insert(tk.END, e); txt.config(state=tk.DISABLED); txt.see(tk.END)
            except: pass

    def clear_logs(self):
        for txt in [self.log_text, self.detail_log_text]:
            txt.config(state=tk.NORMAL); txt.delete(1.0, tk.END); txt.config(state=tk.DISABLED)

    def start_monitoring(self):
        if not self.config.get("tasks"): return
        self.is_monitoring = True; self.start_btn.config(state=tk.DISABLED); self.stop_btn.config(state=tk.NORMAL)
        self.image_cache.clear(); self.task_states.clear(); self.active_scripts.clear()
        self.monitor_thread = threading.Thread(target=self.monitor_loop, daemon=True); self.monitor_thread.start()

    def stop_monitoring(self):
        self.is_monitoring = False; self.start_btn.config(state=tk.NORMAL); self.stop_btn.config(state=tk.DISABLED); self.stop_sound()

    def test_detection(self):
        s = self.task_tree.selection()
        if not s: return
        t = self.config["tasks"][self.task_tree.index(s[0])]
        sc = cv.cvtColor(np.array(pyautogui.screenshot()), cv.COLOR_RGB2BGR)
        f, pos = self.detect_with_cache(sc, t["image_path"], t["threshold"])
        messagebox.showinfo("测试结果", f"匹配: {'成功' if f else '失败'}\n位置: {pos}")

    def init_tray(self):
        try:
            img = Image.new("RGB", (64, 64), (73, 109, 137))
            self.tray = pystray.Icon("monitor", img, "监控工具", menu=pystray.Menu(item("显示", lambda: self.root.deiconify()), item("退出", self.quit_app)))
            threading.Thread(target=self.tray.run, daemon=True).start()
        except: pass

    def quit_app(self, icon, item): self.tray.stop(); self.root.quit()
    def on_closing(self): self.root.withdraw()

def main():
    app = DesktopMonitor()
    app.init_tray()
    app.root.mainloop()

if __name__ == "__main__":
    main()