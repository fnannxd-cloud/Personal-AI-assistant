from PIL import Image, ImageFilter, ImageDraw
import numpy as np, sys
from rembg import remove, new_session

src = sys.argv[1]
out = sys.argv[2]
model = sys.argv[3] if len(sys.argv) > 3 else "isnet-general-use"
img = Image.open(src).convert("RGB")
W, H = img.size
session = new_session(model)
cut = remove(img, session=session, alpha_matting=True,
             alpha_matting_foreground_threshold=240,
             alpha_matting_background_threshold=10,
             alpha_matting_erode_size=10)
alpha = np.array(cut.split()[3]).astype(np.float32) / 255.0
# despill / decontaminate edge: shrink slightly via min filter on alpha
a_img = Image.fromarray((alpha*255).astype(np.uint8)).filter(ImageFilter.MinFilter(3))
alpha = np.array(a_img).astype(np.float32)/255.0
alpha = np.clip((alpha-0.02)/0.96, 0, 1)

# studio backdrop: vertical gradient dark top -> warm light, radial halo behind subject, floor
y = np.linspace(0, 1, H)[:, None]
x = np.linspace(0, 1, W)[None, :]
top = np.array([58, 62, 72], float); mid = np.array([150, 152, 158], float); floor_c = np.array([205, 200, 192], float)
bg = np.zeros((H, W, 3))
for c in range(3):
    bg[:, :, c] = np.where(y < 0.72, top[c] + (mid[c]-top[c])*(y/0.72), mid[c] + (floor_c[c]-mid[c])*((y-0.72)/0.28))
# radial halo centered upper-middle
d = np.sqrt(((x-0.5)*1.15)**2 + ((y-0.38)*1.0)**2)
halo = np.clip(1-d*1.6, 0, 1)**2 * 55
bg += halo[:, :, None]
# vignette
vig = 1 - 0.28*np.clip(np.sqrt(((x-0.5)*1.3)**2+((y-0.5)*1.1)**2)-0.35, 0, 1)
bg *= vig[:, :, None]
bg = np.clip(bg, 0, 255)
bg_img = Image.fromarray(bg.astype(np.uint8))

# contact shadow from alpha, squashed at feet
shadow = Image.new("L", (W, H), 0)
sa = Image.fromarray((alpha*255).astype(np.uint8))
# take lower part, blur heavily, darken floor ellipse under bbox
bbox = sa.getbbox()
draw = ImageDraw.Draw(shadow)
if bbox:
    x0, y0, x1, y1 = bbox
    cx = (x0+x1)//2; fw = int((x1-x0)*0.62)
    draw.ellipse([cx-fw//2, y1-int(H*0.035), cx+fw//2, y1+int(H*0.012)], fill=150)
shadow = shadow.filter(ImageFilter.GaussianBlur(18))
bg_np = np.array(bg_img).astype(float)
sh = np.array(shadow).astype(float)/255.0
bg_np *= (1 - 0.45*sh[:, :, None])
bg_img = Image.fromarray(np.clip(bg_np,0,255).astype(np.uint8))

fg = np.array(img).astype(float)
a = alpha[:, :, None]
# slight warm/contrast match to studio light on subject edges only is skipped; keep original pixels
comp = fg*a + np.array(bg_img).astype(float)*(1-a)
Image.fromarray(np.clip(comp,0,255).astype(np.uint8)).save(out, quality=95)
# also save alpha preview stats
print("size", W, H, "bbox", bbox, "alpha_mean", float(alpha.mean()))
