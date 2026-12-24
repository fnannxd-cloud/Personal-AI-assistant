"""مهارة تغيير الخلفية الاحترافية: قص دقيق + إضاءة + تحسين جودة.
ISNet + U2Net ensemble matting, despill, studio relight, color enhance."""
from PIL import Image, ImageFilter, ImageDraw, ImageEnhance
import numpy as np, sys
from rembg import remove, new_session

def alpha_for(img):
    alphas=[]
    for m in ["isnet-general-use","u2net_human_seg"]:
        s=new_session(m)
        cut=remove(img, session=s, alpha_matting=True,
                   alpha_matting_foreground_threshold=240,
                   alpha_matting_background_threshold=10,
                   alpha_matting_erode_size=8)
        alphas.append(np.array(cut.split()[3]).astype(np.float32)/255)
    a=np.minimum(alphas[0], alphas[1])
    a=np.where(alphas[1]>0.5, alphas[0], a)  # ISNet detail inside person
    # despill: shrink edge 1px, kill faint fringe
    a_img=Image.fromarray((a*255).astype(np.uint8)).filter(ImageFilter.MinFilter(3))
    a=np.array(a_img).astype(np.float32)/255
    return np.clip((a-0.03)/0.94,0,1)

def enhance_subject(img):
    img=ImageEnhance.Color(img).enhance(1.18)       # ألوان ظاهرة مش باهتة
    img=ImageEnhance.Contrast(img).enhance(1.10)
    img=ImageEnhance.Brightness(img).enhance(1.04)
    img=ImageEnhance.Sharpness(img).enhance(1.35)   # نظافة تفاصيل
    return img

def studio_bg(W,H):
    y=np.linspace(0,1,H)[:,None]; x=np.linspace(0,1,W)[None,:]
    top=np.array([52,56,66],float); mid=np.array([148,150,156],float); fl=np.array([208,202,194],float)
    bg=np.zeros((H,W,3))
    for c in range(3):
        bg[:,:,c]=np.where(y<0.72, top[c]+(mid[c]-top[c])*(y/0.72), mid[c]+(fl[c]-mid[c])*((y-0.72)/0.28))
    d=np.sqrt(((x-0.5)*1.15)**2+((y-0.38))**2)
    bg+= (np.clip(1-d*1.6,0,1)**2*58)[:,:,None]     # هالة إضاءة خلف الشخص
    vig=1-0.28*np.clip(np.sqrt(((x-0.5)*1.3)**2+((y-0.5)*1.1)**2)-0.35,0,1)
    return np.clip(bg*vig[:,:,None],0,255)

def change_background(src,out):
    img=Image.open(src).convert("RGB"); W,H=img.size
    alpha=alpha_for(img)
    bg=studio_bg(W,H)
    # contact shadow
    sa=Image.fromarray((alpha*255).astype(np.uint8)); bbox=sa.getbbox()
    shadow=Image.new("L",(W,H),0); dr=ImageDraw.Draw(shadow)
    if bbox:
        x0,y0,x1,y1=bbox; cx=(x0+x1)//2; fw=int((x1-x0)*0.62)
        dr.ellipse([cx-fw//2,y1-int(H*0.035),cx+fw//2,y1+int(H*0.012)],fill=155)
    shadow=shadow.filter(ImageFilter.GaussianBlur(18))
    bg*= (1-0.45*(np.array(shadow).astype(float)/255)[:,:,None])
    fg=np.array(enhance_subject(img)).astype(float)
    a=alpha[:,:,None]
    comp=fg*a+bg*(1-a)
    Image.fromarray(np.clip(comp,0,255).astype(np.uint8)).save(out,quality=96)
    print("done",W,H,"bbox",bbox)

if __name__=="__main__":
    change_background(sys.argv[1],sys.argv[2])
