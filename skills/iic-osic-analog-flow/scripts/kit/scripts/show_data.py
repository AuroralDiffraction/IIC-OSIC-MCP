"""Display a file's bytes as RGB pixels (1:1, top-left of the screen) for a few seconds.
Layout: magic b'CLDATA01' + 4-byte big-endian length + payload, padded to a multiple of 3."""
import struct, sys, tkinter as tk
from PIL import Image, ImageTk

data = open(sys.argv[1], "rb").read()
secs = float(sys.argv[2]) if len(sys.argv) > 2 else 10
W = int(sys.argv[3]) if len(sys.argv) > 3 else 1200
blob = b"CLDATA01" + struct.pack(">I", len(data)) + data
blob += b"\x00" * (-len(blob) % (3 * W))
H = len(blob) // (3 * W)
im = Image.frombytes("RGB", (W, H), blob)
root = tk.Tk()
SW, SH = root.winfo_screenwidth(), root.winfo_screenheight()
root.overrideredirect(True)
root.geometry(f"{SW}x{SH}+0+0")
root.configure(bg="white")
ph = ImageTk.PhotoImage(im)
tk.Label(root, image=ph, bg="white", bd=0, highlightthickness=0).place(x=0, y=0, anchor="nw")
root.attributes("-topmost", True)
root.lift()
root.after(int(secs * 1000), root.destroy)
root.mainloop()
