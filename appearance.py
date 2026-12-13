"""Scalable artwork for the native Tk controls."""
import math
from PIL import Image, ImageDraw, ImageTk
from tkinter import ttk

BG = "#101420"
FIELD = "#1b2232"
EDGE = "#414d65"
INK = "#f4f6ff"
BLUE = "#a3b7ff"


def glyph(kind, size=24, color=INK):
    scale = 5
    image = Image.new("RGBA", (120, 120))
    draw = ImageDraw.Draw(image)

    def line(points, width=2):
        draw.line([(round(x*scale), round(y*scale)) for x,y in points], fill=color,
                  width=round(width*scale), joint="curve")

    def box(x,y,w,h,r=2):
        draw.rounded_rectangle((x*5,y*5,(x+w)*5,(y+h)*5),radius=r*5,outline=color,width=9)

    if kind in ("eye", "hidden"):
        for direction in (1, -1):
            line([(1+i/5, 12+direction*7*math.sin(math.pi*i/110)) for i in range(111)])
        draw.ellipse((41,41,79,79),outline=color,width=10)
        if kind == "hidden":
            draw.line((16,8,109,101),fill=FIELD,width=20)
            line([(3,3),(21,21)])
    elif kind == "paste":
        box(4,4,16,18)
        draw.rectangle((38,15,82,30), fill=FIELD)
        box(8,1,8,6)
    elif kind == "stop":
        box(3,3,18,18,3)
    elif kind == "start":
        draw.polygon([(25,10),(108,60),(25,110)],fill=color)
    elif kind == "restart":
        draw.arc((8,8,110,110),40,348,fill=color,width=10)
        line([(14,10),(22,10),(22,2)])
    elif kind == "copy":
        box(2,2,14,14)
        draw.rounded_rectangle((36,36,113,113),radius=10,fill="#1b253b",outline=color,width=9)
    elif kind == "pulse":
        for x,h in enumerate((3,7,10,6,3)):
            line([(2+5*x,12-h),(2+5*x,12+h)])
    elif kind == "windows":
        line([(1,4),(22,1),(22,23),(1,20),(1,4)],1.5)
        line([(10,3),(10,21)],1.5)
        line([(1,12),(22,12)],1.5)
    return ImageTk.PhotoImage(image.resize((size,size),Image.Resampling.LANCZOS))


def status_card(width, height):
    im = Image.new("RGB",(width*3,height*3),BG)
    pen = ImageDraw.Draw(im)
    pen.rounded_rectangle((1,1,width*3-2,height*3-2),42,fill="#192131",outline="#2d394e",width=3)
    return ImageTk.PhotoImage(im.resize((width,height),Image.Resampling.LANCZOS))


def styles(window, font):
    style = ttk.Style(window)
    style.theme_use("clam")
    resources = {}
    def tile(fill, edge, radius=32):
        im = Image.new("RGB",(96,96),FIELD if fill == FIELD else BG)
        ImageDraw.Draw(im).rounded_rectangle((0,0,95,95),radius,fill=fill,outline=edge,width=3)
        return ImageTk.PhotoImage(im.resize((32,32),Image.Resampling.LANCZOS))

    for name,base,hover,edge,fg,pad in [
        ("Primary","#435ff0","#536fff","#6681ff",INK,(15,13)),
        ("Stop","#252b39","#323949","#424b60",INK,(15,13)),
        ("Action",BG,"#202a3c","#35445e",BLUE,(15,7)),
        ("Link",BG,"#202a43",BG,BLUE,(10,6)),
        ("Input",FIELD,FIELD,FIELD,INK,(6,4)),
    ]:
        key = name+".TButton"
        images = [tile(base,edge),tile(hover,edge),tile(base,BLUE),
                  tile("#202737","#30394e") if name in ("Primary","Stop") else tile(base,edge)]
        if name == "Action":
            images = [tile(base,edge,20),tile(hover,"#526787",20),
                      tile(base,"#7f9bc6",20),tile(base,edge,20)]
        resources[name] = images
        style.element_create(name+".surface","image",images[0],("disabled",images[3]),
                             ("focus",images[2]),("active",images[1]),border=12,sticky="nsew")
        style.layout(key,[(name+".surface",{"sticky":"nsew","children":[
            ("Button.padding",{"sticky":"nsew","children":[("Button.label",{"sticky":"nsew"})]})]})])
        style.configure(key,font=(font,12 if name in ("Link","Input","Action") else 13,"bold"),
                        foreground=fg,padding=pad,anchor="center",background=base)
        style.map(key,foreground=[("disabled","#9daec8"),("active","#ffffff")])
    for enabled in (False,True):
        im = Image.new("RGB",(192,104),BG)
        pen=ImageDraw.Draw(im)
        pen.rounded_rectangle((0,0,191,103),52,fill="#526cff" if enabled else "#424b5e")
        x=103 if enabled else 15
        pen.ellipse((x,15,x+74,89),fill=INK)
        resources[enabled]=ImageTk.PhotoImage(im.resize((48,26),Image.Resampling.LANCZOS))
    return resources

