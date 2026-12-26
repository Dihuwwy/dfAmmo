# Pillow is used only for screen capture and PNG output. Avoid bundling every codec.
hiddenimports = ["PIL.PngImagePlugin"]
