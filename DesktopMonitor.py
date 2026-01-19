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
import mss
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import winreg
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
            "autostart": False,
            "monitor_index": 1,
        }
        self.config = self.load_config()

        # 状态变量
        self.is_monitoring = False
        self.is_playing_sound = False
        self.monitor_thread = None
        self.image_cache = {}      
        self.task_states = {}      
        self.last_trigger_times = {} # 修复：取消注释
        self.active_scripts = set() # 正在运行脚本的任务
        self.sct = mss.mss() # 初始化极速截图实例
        self.log_lock = threading.Lock() # 日志写入锁
        self._last_ui_log_time = 0
        self._ui_log_buffer = []
        self._ui_log_throttle_ms = 100 # UI日志更新节流，每100ms更新一次
        self._perf_update_throttle_ms = 50 # 性能数据显示节流，每50ms更新一次
        self._last_perf_update_time = 0


        # 优化：限制 OpenCV 使用的线程数，防止抢占 UI 资源导致卡顿
        try:
            cv.setNumThreads(1)
        except:
            pass

        # 初始化音效引擎
        try:
            pygame.mixer.init()
        except:
            pass

        # 设置 pyautogui 全局延迟，减少 CPU 冲击
        pyautogui.PAUSE = 0.02 # 每次操作后暂停 20ms


        self.init_gui()

    def set_autostart(self, enable=True):
        """设置或取消开机自启动 (Windows 注册表)"""
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        app_name = "DesktopMonitorTool"
        # 获取当前运行的 py 文件路径或 exe 路径
        app_path = os.path.realpath(sys.argv[0])
        
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE)
            if enable:
                winreg.SetValueEx(key, app_name, 0, winreg.REG_SZ, f'"{app_path}"')
            else:
                try:
                    winreg.DeleteValue(key, app_name)
                except FileNotFoundError:
                    pass
            winreg.CloseKey(key)
            return True
        except Exception as e:
            self.log_message(f"设置自启动失败: {e}")
            return False

    def load_config(self):
        """加载配置文件，支持从备份恢复"""
        backup_file = self.config_file + ".bak"
        
        def _read_json(path):
            with open(path, "r", encoding="utf-8") as f:
                config = json.load(f)
                config.setdefault("tasks", [])
                config.setdefault("detection_interval", 1000)
                config.setdefault("global_alert_sound", "")
                config.setdefault("autostart", False)
                config.setdefault("monitor_index", 1)
                return config

        if os.path.exists(self.config_file):
            try:
                return _read_json(self.config_file)
            except Exception as e:
                self.log_message(f"主配置损坏，尝试从备份恢复: {e}")
                if os.path.exists(backup_file):
                    try:
                        return _read_json(backup_file)
                    except:
                        pass
        return self.default_config.copy()

    def save_config(self):
        """保存配置文件并创建备份"""
        try:
            # 先将当前文件重命名为备份文件
            if os.path.exists(self.config_file):
                import shutil
                shutil.copy2(self.config_file, self.config_file + ".bak")
            
            with open(self.config_file, "w", encoding="utf-8") as f:
                json.dump(self.config, f, ensure_ascii=False, indent=4)
        except Exception as e:
            self.log_message(f"保存配置出错: {e}")

    def start_snippet(self, path_var, dialog):
        """开始截图取样流程"""
        # 确保窗口彻底隐藏再截图
        dialog.withdraw() # 隐藏编辑窗口
        self.root.withdraw() # 隐藏主窗口
        self.root.update_idletasks() # 强制更新 UI 状态
        time.sleep(0.3) # 留出时间让窗口隐藏

        def on_snip_done(x1, y1, x2, y2):
            try:
                # 获取当前选中的显示器
                m_idx = self.config.get("monitor_index", 1)
                monitor_info = self.sct.monitors[m_idx]
                
                # 计算相对于整个虚拟屏幕的截图区域
                # mss.grab() 需要 top, left, width, height
                grab_region = {
                    "top": y1,
                    "left": x1,
                    "width": x2 - x1,
                    "height": y2 - y1
                }
                
                sct_img = self.sct.grab(grab_region)
                
                target_dir = "targets"
                if not os.path.exists(target_dir): os.makedirs(target_dir)
                
                filename = f"target_{int(time.time())}.png"
                file_path = os.path.join(target_dir, filename)
                
                # mss 返回的是 BGRA 格式，Pillow 可以直接处理
                img = Image.frombytes("RGB", sct_img.size, sct_img.bgra, "raw", "BGRX")
                img.save(file_path)
                
                path_var.set(os.path.abspath(file_path))
                self.log_message(f"截图已保存: {filename}")
            except Exception as e:
                messagebox.showerror("截图失败", str(e))
            finally:
                self.root.deiconify() # 恢复主窗口显示
                dialog.deiconify() # 恢复编辑窗口显示

        SnippetTool(self.root, on_snip_done)

    def pick_coordinate(self, text_widget):
        """简单的坐标拾取：点击屏幕获取坐标"""
        self.root.withdraw()
        time.sleep(0.3)
        
        def on_pick(x1, y1, x2, y2):
            coord_str = f"{x1}, {y1}"
            text_widget.insert(tk.INSERT, coord_str)
            self.root.deiconify()

        SnippetTool(self.root, on_pick)

    def insert_file_path(self, text_widget):
        """通过文件选择框插入图片路径"""
        f_path = filedialog.askopenfilename()
        if f_path:
            text_widget.insert(tk.INSERT, f_path)

    def insert_screenshot_path(self, text_widget):
        """通过截图工具插入图片路径"""
        dialog = text_widget.winfo_toplevel()
        dialog.withdraw()
        self.root.withdraw()
        self.root.update_idletasks()
        time.sleep(0.3)
        
        def on_snip_done(x1, y1, x2, y2):
            try:
                m_idx = self.config.get("monitor_index", 1)
                monitor_info = self.sct.monitors[m_idx]
                
                grab_region = {
                    "top": y1,
                    "left": x1,
                    "width": x2 - x1,
                    "height": y2 - y1
                }
                
                sct_img = self.sct.grab(grab_region)
                
                target_dir = "targets"
                if not os.path.exists(target_dir): os.makedirs(target_dir)
                
                filename = f"target_{int(time.time())}.png"
                file_path = os.path.join(target_dir, filename)
                
                img = Image.frombytes("RGB", sct_img.size, sct_img.bgra, "raw", "BGRX")
                img.save(file_path)
                
                text_widget.insert(tk.INSERT, os.path.abspath(file_path))
                self.log_message(f"截图已保存: {filename}")
            except Exception as e:
                messagebox.showerror("截图失败", str(e))
            finally:
                self.root.deiconify()
                dialog.deiconify()

        SnippetTool(self.root, on_snip_done)

    def test_task_recognition(self, image_path, threshold):
        """在任务编辑器中测试图片识别效果"""
        if not image_path or not os.path.exists(image_path):
            messagebox.showwarning("测试失败", "请选择有效的图片路径！")
            return

        self.root.withdraw() # 隐藏主窗口，避免干扰截图
        time.sleep(0.3) # 等待窗口隐藏

        try:
            m_idx = self.config.get("monitor_index", 1)
            if m_idx >= len(self.sct.monitors): m_idx = 1
            
            img = np.array(self.sct.grab(self.sct.monitors[m_idx]))
            sc_gray = cv.cvtColor(img, cv.COLOR_BGRA2GRAY)
            
            found, pos = self.detect_with_cache(sc_gray, image_path, threshold)
            
            if found:
                messagebox.showinfo("测试成功", f"在屏幕上找到目标图片！\n中心位置: {pos}")
            else:
                messagebox.showinfo("测试结果", "未在屏幕上找到目标图片。")
        except Exception as e:
            messagebox.showerror("测试失败", f"测试过程中发生错误: {e}")
        finally:
            self.root.deiconify() # 恢复主窗口显示
    def on_closing(self): self.root.withdraw()

    def init_gui(self):
        """初始化图形界面"""
        self.root = ThemedTk(theme="arc")
        self.root.title("实时桌面监控工具")
        self.root.geometry("650x750")
        self.root.resizable(True, True)

        # 统一初始化所有界面变量
        self.interval_var = tk.StringVar(value="1000")
        self.monitor_var = tk.StringVar()
        self.global_sound_var = tk.StringVar()
        self.autostart_var = tk.BooleanVar(value=False)
        self.status_var = tk.StringVar(value="等待启动...")
        self.perf_var = tk.StringVar(value="耗时: 0ms")

        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        self.create_config_tab()
        self.create_monitor_tab()
        self.create_log_tab()

        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)
        self.update_ui_from_config()

    def create_config_tab(self):
        """优化后的任务配置页"""
        self.config_frame = ttk.Frame(self.notebook)
        self.notebook.add(self.config_frame, text=" 任务管理 ")

        # 工具栏
        toolbar = ttk.Frame(self.config_frame, padding=5)
        toolbar.pack(fill=tk.X)
        
        ttk.Button(toolbar, text=" ➕ 添加新任务 ", command=self.add_task_dialog).pack(side=tk.LEFT, padx=5)
        ttk.Button(toolbar, text=" 📝 编辑选中 ", command=self.edit_task_dialog).pack(side=tk.LEFT, padx=5)
        ttk.Button(toolbar, text=" ❌ 删除任务 ", command=self.delete_task).pack(side=tk.LEFT, padx=5)

        # 列表区
        list_group = ttk.Frame(self.config_frame, padding=5)
        list_group.pack(fill=tk.BOTH, expand=True)

        columns = ("name", "condition", "path", "enabled")
        self.task_tree = ttk.Treeview(list_group, columns=columns, show="headings", selectmode="browse")
        self.task_tree.heading("name", text="任务名称")
        self.task_tree.heading("condition", text="触发逻辑")
        self.task_tree.heading("path", text="目标图片路径")
        self.task_tree.heading("enabled", text="启用状态")
        
        self.task_tree.column("name", width=120, anchor=tk.CENTER)
        self.task_tree.column("condition", width=80, anchor=tk.CENTER)
        self.task_tree.column("path", width=250)
        self.task_tree.column("enabled", width=80, anchor=tk.CENTER)
        
        self.task_tree.pack(fill=tk.BOTH, expand=True, side=tk.LEFT)
        self.task_tree.bind("<Double-1>", self.on_task_double_click)
        self.task_tree.bind("<Button-1>", self.on_task_drag_start)
        self.task_tree.bind("<B1-Motion>", self.on_task_drag_motion)
        self.task_tree.bind("<ButtonRelease-1>", self.on_task_drag_drop)

        scrollbar = ttk.Scrollbar(list_group, orient=tk.VERTICAL, command=self.task_tree.yview)
        self.task_tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        # 全局配置折叠区
        global_group = ttk.LabelFrame(self.config_frame, text="其它全局设置", padding=10)
        global_group.pack(fill=tk.X, padx=10, pady=10)

        grid_f = ttk.Frame(global_group)
        grid_f.pack(fill=tk.X)

        ttk.Label(grid_f, text="全局告警音:").grid(row=0, column=0, sticky=tk.W)
        ttk.Entry(grid_f, textvariable=self.global_sound_var, width=50).grid(row=0, column=1, padx=5)
        ttk.Button(grid_f, text="浏览", command=self.browse_global_sound).grid(row=0, column=2)

        ttk.Checkbutton(grid_f, text="开机自启动", variable=self.autostart_var).grid(row=1, column=0, columnspan=2, sticky=tk.W, pady=5)

        ttk.Button(self.config_frame, text=" 保存所有设置 ", command=self.save_settings, padding=5).pack(pady=5)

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
        ref_text.insert(tk.END, "click [x,y]       # 点击(默认当前图中心)\ndouble_click [x,y] # 双击\nright_click [x,y]  # 右键点击\nmove_to x,y        # 移动鼠标\ntype text          # 输入文本\nscroll 500         # 向上滚动500单位\nrun \"C:\\app.exe\"   # 运行程序\nwait 1.5           # 等1.5秒\nkey enter          # 按回车\nsound              # 播提醒音\nwait_until a.png 10 # 等图出现\n# 注释行不执行")
        ref_text.config(state=tk.DISABLED); ref_text.pack(fill=tk.BOTH)

        row = 0
        ttk.Label(left_pane, text="任务名称:").grid(row=row, column=0, sticky=tk.W)
        ttk.Entry(left_pane, textvariable=name_var, width=50).grid(row=row, column=1, pady=5)
        
        row += 1
        ttk.Label(left_pane, text="图片路径:").grid(row=row, column=0, sticky=tk.W)
        ttk.Entry(left_pane, textvariable=path_var, width=50).grid(row=row, column=1, pady=5)
        
        # 按钮容器
        path_btn_f = ttk.Frame(left_pane)
        path_btn_f.grid(row=row, column=2, padx=5)
        ttk.Button(path_btn_f, text="浏览", width=5, command=lambda: path_var.set(filedialog.askopenfilename())).pack(side=tk.LEFT, padx=2)

        row += 1
        ttk.Label(left_pane, text="触发条件:").grid(row=row, column=0, sticky=tk.W)
        ttk.Combobox(left_pane, textvariable=cond_var, values=list(cond_map.values()), state="readonly", width=30).grid(row=row, column=1, pady=5)

        row += 1
        ttk.Label(left_pane, text="动作脚本:").grid(row=row, column=0, sticky=tk.NW)
        script_text = tk.Text(left_pane, width=55, height=12, font=("Consolas", 10), undo=True)
        script_text.grid(row=row, column=1, pady=5)
        if data and "action_script" in data: script_text.insert(tk.END, data["action_script"])


        suggestion_list = tk.Listbox(dialog, height=5, font=("Consolas", 10), exportselection=False, background="#fff9c4")
        commands = ["click", "double_click", "right_click", "move_to", "type", "scroll", "run", "wait", "wait_until", "key", "sound", "enter", "escape", "f5"]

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

        button_frame = ttk.Frame(left_pane)
        button_frame.grid(row=row+2, column=1, pady=15, sticky=tk.W)
        ttk.Button(button_frame, text="测试识别", command=lambda: self.test_task_recognition(path_var.get(), float(thresh_var.get()))).pack(side=tk.LEFT, padx=5)
        ttk.Button(button_frame, text="保存任务", command=save_task).pack(side=tk.LEFT, padx=5)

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
                elif cmd == "double_click":
                    if len(parts) > 1 and "," in parts[1]:
                        x, y = map(int, parts[1].split(","))
                        pyautogui.doubleClick(x, y)
                    elif current_pos:
                        pyautogui.doubleClick(current_pos[0], current_pos[1])
                elif cmd == "right_click":
                    if len(parts) > 1 and "," in parts[1]:
                        x, y = map(int, parts[1].split(","))
                        pyautogui.rightClick(x, y)
                    elif current_pos:
                        pyautogui.rightClick(current_pos[0], current_pos[1])
                elif cmd == "move_to":
                    if len(parts) > 1 and "," in parts[1]:
                        x, y = map(int, parts[1].split(","))
                        pyautogui.moveTo(x, y)
                elif cmd == "type":
                    if len(parts) > 1:
                        text = parts[1].strip('"')
                        # 检查是否包含中文或非ASCII字符
                        if any(ord(c) > 127 for c in text):
                            pyperclip.copy(text)
                            pyautogui.hotkey('ctrl', 'v')
                        else:
                            pyautogui.write(text, interval=0.1)
                elif cmd == "scroll":
                    if len(parts) > 1:
                        pyautogui.scroll(int(parts[1]))
                elif cmd == "run":
                    if len(parts) > 1:
                        os.startfile(parts[1].strip('"'))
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
                    m_idx = self.config.get("monitor_index", 1)
                    if m_idx >= len(self.sct.monitors): m_idx = 1
                    
                    while time.time() - start < timeout:
                        if not self.is_monitoring: break
                        # 使用 mss 极速截图并转为灰度图
                        img = np.array(self.sct.grab(self.sct.monitors[m_idx]))
                        sc_gray = cv.cvtColor(img, cv.COLOR_BGRA2GRAY)
                        success, pos = self.detect_with_cache(sc_gray, sub[0], task.get("threshold", 0.8))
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
        """优化后的监控循环：平滑执行"""
        while self.is_monitoring:
            start_time = time.time()
            try:
                m_idx = self.config.get("monitor_index", 1)
                if m_idx >= len(self.sct.monitors): m_idx = 1
                
                # mss 截图
                img = np.array(self.sct.grab(self.sct.monitors[m_idx]))
                # 预处理：灰度图
                screenshot_gray = cv.cvtColor(img, cv.COLOR_BGRA2GRAY)
                
                for task in self.config.get("tasks", []):
                    if not self.is_monitoring: break
                    name = task.get("name")
                    if not task.get("enabled", True) or name in self.active_scripts: continue
                    
                    # 匹配 (此时 detect_with_cache 内部已包含 50% 降采样优化)
                    found, pos = self.detect_with_cache(screenshot_gray, task.get("image_path"), task.get("threshold", 0.8))
                    
                    last = self.task_states.get(name)
                    self.task_states[name] = found
                    cond = task.get("condition", "exists")
                    
                    if (cond == "exists" and found and last is False) or \
                       (cond == "not_exists" and not found and last is True) or \
                       (last is None and ((cond=="exists" and found) or (cond=="not_exists" and not found))):
                        
                        now = time.time()
                        if now - self.last_trigger_times.get(name, 0) < task.get("cooldown", 5):
                            continue
                        self.last_trigger_times[name] = now

                        self.log_message(f"任务 [{name}] 触发")
                        self.active_scripts.add(name)
                        snd = task.get("sound_path") or self.config.get("global_alert_sound")
                        if snd and os.path.exists(snd): self.play_sound(snd, loop=True)
                        threading.Thread(target=self.execute_task_actions, args=(task, pos), daemon=True).start()
                
                # 计算动态休眠时间，确保检测频率稳定
                elapsed = (time.time() - start_time) * 1000 # 转换为ms
                
                # 性能数据显示节流
                current_time = time.time()
                if (current_time - self._last_perf_update_time) * 1000 >= self._perf_update_throttle_ms:
                    self.perf_var.set(f"耗时: {elapsed:.1f}ms")
                    self._last_perf_update_time = current_time
                
                wait_time = max(0.01, (int(self.config.get("detection_interval", 1000))/1000) - (elapsed/1000))
                time.sleep(wait_time)
            except Exception as e: 
                self.log_message(f"监控异常: {e}")
                time.sleep(1)

    def detect_with_cache(self, screen_gray, path, threshold):
        """性能优化版：使用降采样（Scaling）提高匹配速度"""
        try:
            # 缩放因子：0.5 表示将长宽各缩小一半，像素量减为 1/4
            scale = 0.5
            cache_key = f"gray_scaled_{path}"
            target_scaled = self.image_cache.get(cache_key)
            
            if target_scaled is None:
                img = cv.imdecode(np.fromfile(path, dtype=np.uint8), cv.IMREAD_COLOR)
                if img is not None:
                    # 转换为灰度并预先缩放模板
                    t_gray = cv.cvtColor(img, cv.COLOR_BGR2GRAY)
                    target_scaled = cv.resize(t_gray, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA)
                    self.image_cache[cache_key] = target_scaled
                else:
                    return False, None
            
            # 同样缩放屏幕截图
            screen_scaled = cv.resize(screen_gray, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA)
            
            # 在缩小的图像上进行模板匹配
            res = cv.matchTemplate(screen_scaled, target_scaled, cv.TM_CCOEFF_NORMED)
            _, val, _, loc = cv.minMaxLoc(res)
            
            if val >= threshold:
                # 将坐标还原回原始尺寸
                h, w = target_scaled.shape[:2]
                center_x = int((loc[0] + w // 2) / scale)
                center_y = int((loc[1] + h // 2) / scale)
                return True, (center_x, center_y)
            return False, None
        except Exception as e:
            return False, None

    def create_monitor_tab(self):
        """优化后的监控标签页：分栏布局"""
        self.monitor_frame = ttk.Frame(self.notebook)
        self.notebook.add(self.monitor_frame, text=" 监控主页 ")

        # 主内容容器
        main_content = ttk.Frame(self.monitor_frame, padding=10)
        main_content.pack(fill=tk.BOTH, expand=True)

        # 左侧控制区
        left_ctrl = ttk.LabelFrame(main_content, text="控制中心", padding=15)
        left_ctrl.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 5))

        btn_f = ttk.Frame(left_ctrl)
        btn_f.pack(fill=tk.X, pady=10)
        
        # 这里的样式在不同主题下效果不同，我们通过 padding 增大点击区域
        self.start_btn = ttk.Button(btn_f, text=" ▶ 开始监控 ", command=self.start_monitoring, width=15)
        self.start_btn.pack(side=tk.LEFT, padx=5)
        
        self.stop_btn = ttk.Button(btn_f, text=" ■ 停止监控 ", command=self.stop_monitoring, state=tk.DISABLED, width=15)
        self.stop_btn.pack(side=tk.LEFT, padx=5)
        
        ttk.Button(btn_f, text=" 🔍 测试选中任务 ", command=self.test_detection).pack(side=tk.LEFT, padx=5)

        # 状态显示
        status_f = ttk.Frame(left_ctrl)
        status_f.pack(fill=tk.X, pady=5)
        ttk.Label(status_f, textvariable=self.status_var, font=("Microsoft YaHei", 12, "bold")).pack(side=tk.LEFT)
        ttk.Label(status_f, textvariable=self.perf_var, font=("Consolas", 10), foreground="gray").pack(side=tk.RIGHT)

        self.log_text = tk.Text(left_ctrl, height=15, font=("Microsoft YaHei", 9), state=tk.DISABLED, bg="#fdfdfd")
        self.log_text.pack(fill=tk.BOTH, expand=True, pady=5)

        # 右侧快速设置区
        right_cfg = ttk.LabelFrame(main_content, text="快速参数", padding=10)
        right_cfg.pack(side=tk.RIGHT, fill=tk.Y, padx=(5, 0))

        ttk.Label(right_cfg, text="检测间隔(ms):").pack(anchor=tk.W, pady=(5,0))
        ttk.Entry(right_cfg, textvariable=self.interval_var, width=12).pack(anchor=tk.W, pady=5)

        ttk.Label(right_cfg, text="监控显示器:").pack(anchor=tk.W, pady=(10,0))
        # 重新创建 combobox 以确保它在当前页可用
        self.monitor_combo_quick = ttk.Combobox(right_cfg, textvariable=self.monitor_var, 
                                               values=[f"显示器 {i}" for i in range(len(self.sct.monitors))], 
                                               state="readonly", width=10)
        self.monitor_combo_quick.pack(anchor=tk.W, pady=5)

        ttk.Button(right_cfg, text="立即应用", command=self.quick_save).pack(fill=tk.X, pady=20)
        
    def quick_save(self):
        """快速保存设置"""
        try:
            self.config["detection_interval"] = int(self.interval_var.get())
            # 同步 monitor_index
            self.config["monitor_index"] = self.monitor_combo_quick.current() if self.monitor_combo_quick.current() >= 0 else 1
            self.save_config()
            self.log_message("快速参数已应用")
        except Exception as e:
            messagebox.showerror("错误", f"无效的参数: {e}")

    def create_log_tab(self):
        self.log_frame = ttk.Frame(self.notebook)
        self.notebook.add(self.log_frame, text="详细日志")
        self.detail_log_text = tk.Text(self.log_frame, state=tk.DISABLED)
        self.detail_log_text.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        ttk.Button(self.log_frame, text="清空日志", command=self.clear_logs).pack(pady=5)

    def update_ui_from_config(self):
        self.interval_var.set(str(self.config.get("detection_interval", 1000)))
        self.global_sound_var.set(self.config.get("global_alert_sound", ""))
        self.autostart_var.set(self.config.get("autostart", False))
        m_idx = self.config.get("monitor_index", 1)
        
        # 同步两个页面的显示器下拉框
        m_text = f"显示器 {m_idx}" if m_idx < len(self.sct.monitors) else "显示器 1"
        self.monitor_var.set(m_text)
        
        self.update_task_list()

    def update_task_list(self):
        for i in self.task_tree.get_children(): self.task_tree.delete(i)
        for t in self.config.get("tasks", []):
            self.task_tree.insert("", tk.END, values=(t["name"], "存在" if t["condition"]=="exists" else "消失", t["image_path"], "是" if t["enabled"] else "否"))

    def browse_global_sound(self):
        p = filedialog.askopenfilename(); 
        if p: self.global_sound_var.set(p)

    def on_task_double_click(self, event):
        """双击任务切换启用/禁用状态"""
        item_id = self.task_tree.identify_row(event.y)
        if item_id:
            idx = self.task_tree.index(item_id)
            if 0 <= idx < len(self.config["tasks"]):
                task = self.config["tasks"][idx]
                task["enabled"] = not task.get("enabled", True) # 切换状态
                self.update_task_list()
                self.save_config() # 保存配置
                self.log_message(f"任务 [{task['name']}] 状态已切换为 {'启用' if task['enabled'] else '禁用'}")

    # 拖拽排序相关
    def on_task_drag_start(self, event):
        item_id = self.task_tree.identify_row(event.y)
        if item_id:
            self.drag_item = item_id
            self.drag_y = event.y
            self.task_tree.selection_set(item_id) # 选中被拖拽的项

    def on_task_drag_motion(self, event):
        if self.drag_item:
            # 找到鼠标当前所在的行
            target_item = self.task_tree.identify_row(event.y)
            if target_item and target_item != self.drag_item:
                # 获取目标行的索引
                target_idx = self.task_tree.index(target_item)
                # 移动被拖拽的项到目标位置之前
                self.task_tree.move(self.drag_item, self.task_tree.parent(target_item), target_idx)

    def on_task_drag_drop(self, event):
        if self.drag_item:
            target_item = self.task_tree.identify_row(event.y)
            if target_item:
                # 获取被拖拽任务的原始索引
                old_idx = self.task_tree.index(self.drag_item)
                # 获取目标位置的索引
                new_idx = self.task_tree.index(target_item)

                if old_idx != new_idx:
                    # 调整 self.config["tasks"] 中的顺序
                    task = self.config["tasks"].pop(old_idx)
                    self.config["tasks"].insert(new_idx, task)
                    self.update_task_list()
                    self.save_config()
                    self.log_message(f"任务 [{task['name']}] 顺序已调整")
            
            self.drag_item = None
            self.drag_y = None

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
        try:
            self.config["detection_interval"] = int(self.interval_var.get())
            self.config["global_alert_sound"] = self.global_sound_var.get()
            self.config["autostart"] = self.autostart_var.get()
            
            # 尝试从快捷设置区获取显示器索引
            m_idx = self.monitor_combo_quick.current()
            if m_idx >= 0:
                self.config["monitor_index"] = m_idx
            
            self.set_autostart(self.config["autostart"])
            self.save_config()
            self.log_message("所有设置已保存并生效")
        except Exception as e:
            messagebox.showerror("保存失败", f"参数错误: {e}")

    def log_message(self, m):
        """线程安全的日志记录，支持文件持久化和自动清理"""
        now_dt = datetime.now()
        t_str = now_dt.strftime("%H:%M:%S")
        date_str = now_dt.strftime("%Y-%m-%d")
        e = f"[{t_str}] {m}\n"
        print(e.strip())
        
        # 写入文件
        try:
            with self.log_lock:
                log_dir = "logs"
                if not os.path.exists(log_dir): os.makedirs(log_dir)
                log_path = os.path.join(log_dir, f"{date_str}.log")
                with open(log_path, "a", encoding="utf-8") as f:
                    f.write(e)
            
            # 每天检查一次清理（简单的清理逻辑：如果随机数命中）
            if now_dt.second == 0 and now_dt.minute % 30 == 0:
                self._cleanup_old_logs(log_dir, days=7)
        except:
            pass

        # 使用 after 确保在主线程中更新 UI
        if hasattr(self, "root") and self.root.winfo_exists():
            self.root.after(0, lambda: self._safe_update_log(e))

    def _cleanup_old_logs(self, log_dir, days=7):
        """清理旧日志"""
        try:
            import time
            now = time.time()
            for f in os.listdir(log_dir):
                f_path = os.path.join(log_dir, f)
                if os.stat(f_path).st_mtime < now - (days * 86400):
                    os.remove(f_path)
        except:
            pass

    def _safe_update_log(self, text):
        """主线程更新日志逻辑（节流）"""
        self._ui_log_buffer.append(text)
        now = time.time()
        if (now - self._last_ui_log_time) * 1000 >= self._ui_log_throttle_ms:
            self._process_log_buffer()
            self._last_ui_log_time = now
        # 否则，如果还没有调度，就调度一个
        elif not hasattr(self, "_log_update_scheduled") or not self._log_update_scheduled:
            self.root.after(self._ui_log_throttle_ms, self._process_log_buffer)
            self._log_update_scheduled = True

    def _process_log_buffer(self):
        """处理日志缓冲区，一次性更新 UI"""
        self._log_update_scheduled = False
        if not self._ui_log_buffer: return

        combined_text = "".join(self._ui_log_buffer)
        self._ui_log_buffer.clear()

        for txt in [self.log_text, self.detail_log_text]:
            try:
                if txt.winfo_exists():
                    txt.config(state=tk.NORMAL)
                    txt.insert(tk.END, combined_text)
                    
                    # 自动清理：超过500行则删除旧日志
                    line_count = int(txt.index('end-1c').split('.')[0])
                    if line_count > 500:
                        txt.delete("1.0", f"{line_count - 499}.0") # 保留最后500行
                        
                    txt.config(state=tk.DISABLED)
                    txt.see(tk.END)
            except:
                pass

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
        # 获取配置的显示器索引
        m_idx = self.config.get("monitor_index", 1)
        if m_idx >= len(self.sct.monitors): m_idx = 1
        
        # 使用 mss 极速获取截图进行测试
        img = np.array(self.sct.grab(self.sct.monitors[m_idx]))
        sc_gray = cv.cvtColor(img, cv.COLOR_BGRA2GRAY)
        f, pos = self.detect_with_cache(sc_gray, t["image_path"], t["threshold"])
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