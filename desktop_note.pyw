import tkinter as tk
import ctypes
from ctypes import wintypes
import json
import math
import os
import subprocess
import tempfile
from fractions import Fraction
from tkinter import filedialog, messagebox
from pathlib import Path

TEXT = "点击这里编辑便签"
STATE_FILE = Path(__file__).with_name("便签数据.json")

def load_state():
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}

state = load_state()
image_path = state.get("image", "")
COLORS = [("雾白", "#FFFFFF"), ("奶油", "#FFF4D6"), ("薄荷", "#E4F5EC"), ("天蓝", "#E7F0FF"), ("薰衣草", "#F0EAFE"), ("蜜桃", "#FCE8E4")]
INK, MUTED, LINE, ACCENT = "#24262B", "#858992", "#E8EAF0", "#5C78E8"
KEY = "#FF00FF"  # transparent chroma key outside the rounded card

root = tk.Tk()
root.title("桌面便签")
size = state.get("size", [380, 220])
if not isinstance(size, list) or len(size) != 2 or not all(isinstance(n, int) for n in size):
    size = [380, 220]
root.geometry(f"{max(300,min(size[0],root.winfo_screenwidth()))}x{max(190,min(size[1],root.winfo_screenheight()))}+18+18")
root.minsize(300, 190)
root.overrideredirect(True)
root.configure(bg=KEY)
root.attributes("-transparentcolor", KEY)
root.attributes("-alpha", 1.0)

canvas = tk.Canvas(root, bg=KEY, bd=0, highlightthickness=0)
canvas.pack(fill="both", expand=True)
card = tk.Frame(canvas, bg=COLORS[0][1])
card_id = canvas.create_window(0, 0, anchor="nw", window=card)

# Paint an antialiased-looking rounded silhouette and clip the card just inside it.
def rounded_points(x1, y1, x2, y2, r):
    pts=[]
    for cx,cy,start in [(x2-r,y1+r,-90),(x2-r,y2-r,0),(x1+r,y2-r,90),(x1+r,y1+r,180)]:
        for i in range(13):
            import math
            a=math.radians(start+i*90/12)
            pts.append((cx+r*math.cos(a),cy+r*math.sin(a)))
    return pts

def layout(event=None):
    w,h=canvas.winfo_width(),canvas.winfo_height()
    canvas.delete("shape")
    pts=rounded_points(1,1,w-1,h-1,18)
    canvas.create_polygon(pts, smooth=True, splinesteps=32, fill=current_color.get(), outline=LINE, width=1, tags="shape")
    canvas.coords(card_id, 1, 1)
    canvas.itemconfigure(card_id, width=max(1,w-2), height=max(1,h-2))
    canvas.tag_lower("shape")

current_color=tk.StringVar(value=COLORS[0][1])
header=tk.Frame(card,bg=COLORS[0][1],height=42)
header.pack(fill="x",padx=14,pady=(7,0)); header.pack_propagate(False)
mark=tk.Canvas(header,width=20,height=20,bg=COLORS[0][1],highlightthickness=0)
mark.pack(side="left",pady=10); mark.create_oval(2,2,18,18,fill=ACCENT,outline=""); mark.create_text(10,10,text="N",fill="white",font=("Segoe UI",9,"bold"))
tk.Label(header,text="便签",bg=COLORS[0][1],fg=INK,font=("Segoe UI",10,"bold")).pack(side="left",padx=(8,0))
tk.Label(header,text="桌面小组件",bg=COLORS[0][1],fg=MUTED,font=("Segoe UI",9)).pack(side="left",padx=8)

def btn(label,cmd,hover):
    b=tk.Button(header,text=label,command=cmd,bd=0,bg=COLORS[0][1],fg=MUTED,activebackground=hover,activeforeground=INK,font=("Segoe UI",12),width=3,cursor="hand2",takefocus=False)
    b.pack(side="right",padx=(2,0),pady=5); return b
btn("×",root.destroy,"#FDECEC")
btn("–",root.iconify,"#F0F1F3")
settings_btn=btn("◉",lambda: toggle_settings(),"#F0F1F3")
separator=tk.Frame(card,bg=LINE,height=1); separator.pack(fill="x",padx=14)
note_area=tk.Frame(card,bg=COLORS[0][1])
note_area.pack(fill="both",expand=True,padx=1,pady=(1,0))
preview=tk.Canvas(note_area,bd=0,highlightthickness=0,bg=COLORS[0][1])
body=tk.Text(note_area,wrap="word",bd=0,bg=COLORS[0][1],fg=INK,insertbackground=ACCENT,padx=17,pady=13,font=("宋体",18),undo=True,relief="flat",selectbackground="#E5EBFF",selectforeground=INK,spacing1=3)
body.place(x=0,y=0,relwidth=1,relheight=1); body.insert("1.0",state.get("text", TEXT))
body.edit_reset()
body.edit_modified(False)

def save_state():
    data = {"text": body.get("1.0", "end-1c"), "color": current_color.get(), "opacity": float(opacity.get()), "image": image_path, "size": [root.winfo_width(), root.winfo_height()]}
    try:
        temp = STATE_FILE.with_suffix(".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        temp.replace(STATE_FILE)
    except OSError as exc:
        from tkinter import messagebox
        messagebox.showerror("保存失败", str(exc), parent=root)

def on_text_changed(event=None):
    if body.edit_modified():
        body.edit_modified(False)
        save_state()

body.bind("<<Modified>>", on_text_changed)

photo = None
scaled_photo = None
editing = False
resize_job = None
render_size = None

def draw_preview(event=None):
    global scaled_photo, resize_job
    if not photo or editing:
        return
    w, h = preview.winfo_width(), preview.winfo_height()
    if w < 2 or h < 2:
        return
    # Render after resizing stops, using Windows bicubic interpolation.
    if resize_job:
        root.after_cancel(resize_job)
    resize_job = root.after(160, lambda: render_preview(w, h))

def render_preview(w, h):
    global scaled_photo, resize_job
    resize_job = None
    if not photo or editing or w < 2 or h < 2:
        return
    script = r'''Add-Type -AssemblyName System.Drawing
$src=[System.Drawing.Image]::FromFile($env:NOTE_IMAGE_SRC)
$bmp=New-Object System.Drawing.Bitmap([int]$env:NOTE_W,[int]$env:NOTE_H)
$g=[System.Drawing.Graphics]::FromImage($bmp)
try {
 $g.InterpolationMode=[System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
 $g.PixelOffsetMode=[System.Drawing.Drawing2D.PixelOffsetMode]::HighQuality
 $scale=[Math]::Max(([double]$bmp.Width/$src.Width),([double]$bmp.Height/$src.Height))
 $w=[int][Math]::Ceiling($src.Width*$scale); $h=[int][Math]::Ceiling($src.Height*$scale)
 $rect=New-Object System.Drawing.Rectangle([int](($bmp.Width-$w)/2),[int](($bmp.Height-$h)/2),$w,$h)
 $g.DrawImage($src,$rect)
 $bmp.Save($env:NOTE_IMAGE_DST,[System.Drawing.Imaging.ImageFormat]::Png)
} finally { $g.Dispose(); $bmp.Dispose(); $src.Dispose() }'''
    try:
        with tempfile.TemporaryDirectory() as folder:
            out = str(Path(folder) / "render.png")
            env = os.environ.copy()
            env.update(NOTE_IMAGE_SRC=image_path, NOTE_IMAGE_DST=out, NOTE_W=str(w), NOTE_H=str(h))
            subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], env=env, check=True, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            scaled_photo = tk.PhotoImage(file=out)
    except (OSError, subprocess.CalledProcessError, tk.TclError):
        scaled_photo = photo
    preview.delete("all")
    preview.create_image(w/2, h/2, image=scaled_photo)
    text = body.get("1.0", "end-1c")
    # A subtle shadow keeps text legible on busy photos.
    preview.create_text(18+1, 14+2, anchor="nw", text=text, width=max(1,w-36), font=("宋体",18), fill="#555555")
    preview.create_text(18, 14, anchor="nw", text=text, width=max(1,w-36), font=("宋体",18), fill="white")

def show_preview():
    global editing
    editing = False
    if photo:
        body.place_forget()
        preview.place(x=0,y=0,relwidth=1,relheight=1)
        tk.Misc.lift(preview)
        draw_preview()
    else:
        preview.place_forget()
        body.place(x=0,y=0,relwidth=1,relheight=1)

def edit_image_note(event=None):
    global editing
    editing = True
    preview.place_forget()
    body.place(x=0,y=0,relwidth=1,relheight=1)
    body.lift()
    body.focus_set()

preview.bind("<Configure>", draw_preview)
preview.bind("<Button-1>", edit_image_note)
def finish_edit(event=None):
    save_state()
    show_preview()
    return "break"

body.bind("<Control-Return>", finish_edit)
body.bind("<Escape>", finish_edit)
btn("✓", finish_edit, "#F0F1F3")

def load_photo(path):
    global photo
    try:
        photo = tk.PhotoImage(file=path)
    except (tk.TclError, OSError):
        photo = None
    show_preview()

def choose_image():
    global image_path
    source = filedialog.askopenfilename(parent=root, title="选择背景图", filetypes=[("图片", "*.png *.jpg *.jpeg *.bmp *.gif"), ("所有文件", "*.*")])
    if not source:
        return
    target = STATE_FILE.with_name("便签背景.png")
    # Windows imaging support converts common formats to a local PNG.
    script = "Add-Type -AssemblyName System.Drawing; $im=[System.Drawing.Image]::FromFile($env:NOTE_IMAGE_SRC); try { $im.Save($env:NOTE_IMAGE_DST, [System.Drawing.Imaging.ImageFormat]::Png) } finally { $im.Dispose() }"
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        temp = str(Path(folder) / "image.png")
        env = os.environ.copy()
        env.update(NOTE_IMAGE_SRC=source, NOTE_IMAGE_DST=temp)
        try:
            subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], env=env, check=True, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            import shutil
            shutil.copyfile(temp, target)
        except (OSError, subprocess.CalledProcessError) as exc:
            messagebox.showerror("图片加载失败", str(exc), parent=root)
            return
    image_path = str(target)
    load_photo(image_path)
    save_state()

def remove_image():
    global image_path
    image_path = ""
    load_photo("")
    save_state()

settings=tk.Frame(card,bg=COLORS[0][1])
color_row=tk.Frame(settings,bg=COLORS[0][1]); color_row.pack(fill="x",padx=14,pady=(5,1))
tk.Label(color_row,text="背景",bg=COLORS[0][1],fg=MUTED,font=("Segoe UI",9)).pack(side="left",padx=(0,7))

def recolor(color):
    current_color.set(color)
    for widget in (card,header,mark,body,note_area,settings,color_row):
        widget.configure(bg=color)
    for child in header.winfo_children():
        if isinstance(child,tk.Label): child.configure(bg=color)
        elif isinstance(child,tk.Button): child.configure(bg=color)
    for child in color_row.winfo_children():
        if isinstance(child,tk.Label): child.configure(bg=color)
    layout()
    save_state()

def select_color(color):
    remove_image()
    recolor(color)

for name,color in COLORS:
    sw=tk.Button(color_row,bg=color,activebackground=color,bd=1,relief="solid",width=2,command=lambda c=color:select_color(c),takefocus=False,cursor="hand2")
    sw.pack(side="left",padx=2)
image_row=tk.Frame(settings,bg=COLORS[0][1]); image_row.pack(fill="x",padx=14,pady=3)
tk.Button(image_row,text="选择背景图…",command=choose_image,bd=0,padx=8,pady=3,cursor="hand2").pack(side="left")
tk.Button(image_row,text="移除图片",command=remove_image,bd=0,padx=8,pady=3,cursor="hand2").pack(side="left",padx=6)
opacity_row=tk.Frame(settings,bg=COLORS[0][1]); opacity_row.pack(fill="x",padx=14,pady=(0,6))
tk.Label(opacity_row,text="透明度",bg=COLORS[0][1],fg=MUTED,font=("Segoe UI",9)).pack(side="left")
opacity=tk.DoubleVar(value=1.0)
def change_opacity(value):
    root.attributes("-alpha", float(value))
    save_state()

scale=tk.Scale(opacity_row,from_=0.45,to=1.0,resolution=0.05,orient="horizontal",showvalue=False,variable=opacity,bd=0,highlightthickness=0,bg=COLORS[0][1],troughcolor=LINE,activebackground=ACCENT,length=160,command=change_opacity)
scale.pack(side="right",fill="x",expand=True,padx=(8,0))
settings_open=False
def toggle_settings():
    global settings_open
    if settings_open: settings.pack_forget()
    else: settings.pack(fill="x",after=separator)
    settings_open=not settings_open

# Drag the header; keep this window at the bottom of the normal z-order.
user32=ctypes.windll.user32
HWND_BOTTOM=1
SWP_NOSIZE=0x0001; SWP_NOMOVE=0x0002; SWP_NOACTIVATE=0x0010; SWP_NOOWNERZORDER=0x0200

def send_to_bottom():
    try:
        hwnd=root.winfo_id()
        user32.SetWindowPos(wintypes.HWND(hwnd),wintypes.HWND(HWND_BOTTOM),0,0,0,0,SWP_NOMOVE|SWP_NOSIZE|SWP_NOACTIVATE|SWP_NOOWNERZORDER)
    except Exception: pass
    root.after(700,send_to_bottom)

def start_move(event): root._drag=(event.x_root-root.winfo_x(),event.y_root-root.winfo_y())
def move(event):
    if hasattr(root,"_drag"): root.geometry(f"+{event.x_root-root._drag[0]}+{event.y_root-root._drag[1]}")
for w in (header,mark):
    w.bind("<Button-1>",start_move); w.bind("<B1-Motion>",move)
for w in header.winfo_children():
    if not isinstance(w,tk.Button): w.bind("<Button-1>",start_move); w.bind("<B1-Motion>",move)
canvas.bind("<Configure>",layout)

# The lower right grip works with the borderless window.
grip = tk.Label(card, text="◢", bg=COLORS[0][1], fg=MUTED, cursor="size_nw_se", font=("Segoe UI", 10))
grip.place(relx=1, rely=1, anchor="se")
def resize_start(event):
    root._resize = (event.x_root, event.y_root, root.winfo_width(), root.winfo_height())
def resize_drag(event):
    if hasattr(root, "_resize"):
        x,y,w,h = root._resize
        root.geometry(f"{max(300,w+event.x_root-x)}x{max(190,h+event.y_root-y)}")
grip.bind("<Button-1>", resize_start)
grip.bind("<B1-Motion>", resize_drag)
grip.bind("<ButtonRelease-1>", lambda event: save_state())
saved_color = state.get("color")
if saved_color in [color for _, color in COLORS]:
    recolor(saved_color)
saved_opacity = state.get("opacity", 1.0)
if isinstance(saved_opacity, (int, float)) and 0.45 <= saved_opacity <= 1.0:
    opacity.set(saved_opacity)
    root.attributes("-alpha", saved_opacity)
if image_path:
    load_photo(image_path)
root.after(250,send_to_bottom)
root.mainloop()


