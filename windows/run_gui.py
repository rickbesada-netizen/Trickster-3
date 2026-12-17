import os
import sys


def classic() -> None:
    if sys.platform == "win32":
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)   # sharp text on high-resolution screens
        except (AttributeError, OSError):
            pass
    from trickster.gui import main
    main()


def start() -> None:
    if "--classic" in sys.argv[1:]:
        classic()
        return
    try:
        from trickster.desktop import main
        main()
    except Exception as exc:   # for example, Microsoft's WebView2 is missing on an old Windows
        if os.environ.get("TRICKSTER_SMOKE_FILE"):
            raise
        print(f"The modern screen couldn't start ({exc}). Opening the older one.", file=sys.stderr)
        classic()


if __name__ == "__main__":
    start()
