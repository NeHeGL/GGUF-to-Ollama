"""Makes icon.png / icon.ico: rounded dark-teal square, 'GGUF' over an arrow over an 'ollama' pill."""
from PIL import Image, ImageDraw, ImageFont
S = 1024
im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(im)
d.rounded_rectangle([0, 0, S - 1, S - 1], radius=200, fill=(18, 40, 42, 255))
d.rounded_rectangle([40, 40, S - 41, S - 41], radius=170, outline=(20, 184, 166, 255), width=14)
def font(sz):
    for f in ("segoeuib.ttf", "arialbd.ttf"):
        try:
            return ImageFont.truetype("C:/Windows/Fonts/" + f, sz)
        except OSError:
            pass
    return ImageFont.load_default()
d.text((S // 2, 290), "GGUF", font=font(250), fill=(255, 255, 255, 255), anchor="mm")
d.polygon([(S // 2 - 90, 470), (S // 2 + 90, 470), (S // 2 + 90, 560), (S // 2 + 160, 560), (S // 2, 700), (S // 2 - 160, 560), (S // 2 - 90, 560)], fill=(94, 234, 212, 255))
d.rounded_rectangle([S // 2 - 280, 740, S // 2 + 280, 900], radius=80, fill=(20, 184, 166, 255))
d.text((S // 2, 822), "ollama", font=font(120), fill=(6, 32, 28, 255), anchor="mm")
im.save("icon.png")
im.save("icon.ico", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
