"""Show an image full-screen (borderless, white background) on the X display for a few seconds."""
import sys, tkinter as tk
from PIL import Image, ImageTk

path = sys.argv[1]
secs = float(sys.argv[2]) if len(sys.argv) > 2 else 8
root = tk.Tk()
W, H = root.winfo_screenwidth(), root.winfo_screenheight()
root.overrideredirect(True)
root.geometry(f"{W}x{H}+0+0")
root.configure(bg="white")
im = Image.open(path).convert("RGB")
im.thumbnail((W, H), Image.LANCZOS)
ph = ImageTk.PhotoImage(im)
tk.Label(root, image=ph, bg="white", bd=0).place(relx=0.5, rely=0.5, anchor="center")
root.attributes("-topmost", True)
root.lift()
root.after(int(secs * 1000), root.destroy)
root.mainloop()
