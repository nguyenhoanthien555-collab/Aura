"""
Cyberpunk Verification Target Window for AURA Real-World Hands-On Verification.
Runs natively on WinSta0\\default desktop.
"""

import sys
import tkinter as tk
from pathlib import Path

def main():
    root = tk.Tk()
    root.title("AURA Computer Use — Real-World Verification Target")
    root.geometry("800x520+560+260")
    root.configure(bg="#090D16")
    root.attributes("-topmost", True)

    # Top Cyber Header
    header = tk.Frame(root, bg="#0F172A", height=50)
    header.pack(fill="x", side="top")
    
    title_lbl = tk.Label(
        header,
        text="⚡ AURA REAL-WORLD COMPUTER USE VERIFICATION",
        font=("Consolas", 14, "bold"),
        fg="#38BDF8",
        bg="#0F172A",
        padx=15,
        pady=10,
    )
    title_lbl.pack(side="left")

    status_badge = tk.Label(
        header,
        text="● AWAITING AGENT",
        font=("Consolas", 11, "bold"),
        fg="#F59E0B",
        bg="#1E293B",
        padx=10,
        pady=5,
    )
    status_badge.pack(side="right", padx=15)

    # Content Frame
    body = tk.Frame(root, bg="#090D16", padx=20, pady=15)
    body.pack(fill="both", expand=True)

    info_lbl = tk.Label(
        body,
        text="// Target input area: Click inside, type verification signature, then click VERIFY below",
        font=("Consolas", 10),
        fg="#64748B",
        bg="#090D16",
        anchor="w",
    )
    info_lbl.pack(fill="x", pady=(0, 10))

    # Text box
    txt = tk.Text(
        body,
        width=75,
        height=10,
        bg="#111827",
        fg="#F1F5F9",
        insertbackground="#38BDF8",
        font=("Consolas", 11),
        relief="solid",
        bd=1,
        padx=10,
        pady=10,
    )
    txt.pack(fill="both", expand=True, pady=(0, 15))
    txt.focus_set()

    # Success callback
    def on_verify():
        content = txt.get("1.0", "end-1c").strip()
        if "VERIFICATION PASSED" in content or len(content) > 10:
            status_badge.config(text="● 100% VERIFIED & OPERATIONAL", fg="#10B981", bg="#064E3B")
            title_lbl.config(fg="#10B981")
            verify_btn.config(text="[ PASSED ]", bg="#059669", state="disabled")
            Path("target_ui_verified.txt").write_text(content, encoding="utf-8")
        else:
            status_badge.config(text="● INPUT EMPTY", fg="#EF4444")

    # Action Button
    btn_frame = tk.Frame(body, bg="#090D16")
    btn_frame.pack(fill="x")

    verify_btn = tk.Button(
        btn_frame,
        text="[ VERIFY & CONFIRM ACTION ]",
        font=("Consolas", 12, "bold"),
        fg="#FFFFFF",
        bg="#2563EB",
        activebackground="#1D4ED8",
        activeforeground="#FFFFFF",
        relief="flat",
        padx=20,
        pady=8,
        command=on_verify,
        cursor="hand2",
    )
    verify_btn.pack(side="right")

    # Auto close after 30s timeout safety
    root.after(30000, root.destroy)
    root.mainloop()

if __name__ == "__main__":
    main()
