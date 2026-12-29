import os
from PIL import Image, ImageCms, ExifTags
from sklearn.cluster import KMeans
from pathlib import Path
import numpy as np


K=8
KOLORY=32
LICZBA_PALET=4


srgb_profile = ImageCms.createProfile(colorSpace="sRGB")
lab_profile = ImageCms.createProfile(colorSpace="LAB")

srgb_to_lab=ImageCms.buildTransformFromOpenProfiles(inputProfile=srgb_profile, 
                                                    outputProfile=lab_profile, 
                                                    inMode="RGB", 
                                                    outMode="LAB")

lab_to_srgb=ImageCms.buildTransformFromOpenProfiles(inputProfile=lab_profile, 
                                                    outputProfile=srgb_profile, 
                                                    inMode="LAB", 
                                                    outMode="RGB")
    
try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
    HEIF_ENABLED = True
except ImportError:
    HEIF_ENABLED = False

# ================= KONFIGURACJA =================
OWNER_NAME = "Szymon"
PHOTOS_FOLDER = r"/Users/szymon/Pictures/zdjecia"
#PHOTOS_FOLDER=r'/Users/szymon/Documents/Nowy folder (8)'
VALID_EXTENSIONS = (".heic", ".heif", ".jpg", ".jpeg", ".png", ".webp")


def is_screenshot(img,filename):
    exif = img.getexif()
    exif_ifd = exif.get_ifd(ExifTags.IFD.Exif) if exif else {}
    if "screenshot" in str(exif_ifd.get(ExifTags.Base.UserComment, "")).lower() or "screenshot" in filename.lower() or "zrzut" in filename.lower():
        return True
    if any(
        tag in exif_ifd
        for tag in (
            ExifTags.Base.ExposureTime,
            ExifTags.Base.FNumber,
            ExifTags.Base.ISOSpeedRatings,
        )
    ):
        return False
    
    return False

def main():
    if not os.path.exists(PHOTOS_FOLDER):
        print(f"Błąd: Folder '{PHOTOS_FOLDER}' nie istnieje.")
        return

    if not HEIF_ENABLED:
        print(
            "Uwaga: Brak biblioteki 'pillow-heif' — pliki .HEIC zostaną pominięte! "
            "Zainstaluj: /usr/local/bin/python3 -m pip install pillow-heif"
        )

    print(f"Skanowanie folderu: {PHOTOS_FOLDER} dla osoby: {OWNER_NAME} (tylko iPhone)...")
    c=0
    palety_list=[]
    wagi=[]
    for root, _, files in os.walk(PHOTOS_FOLDER):
        if Path(root).name == "nowe":
            continue
        for filename in files:
            if filename.startswith("._"): 
                continue
            ext = os.path.splitext(filename)[1].lower()
            if ext in VALID_EXTENSIONS:
                filepath = os.path.join(root, filename)
                with Image.open(filepath) as img:
                    if is_screenshot(img,filename):
                        print(f"Pominięto: {filename}")
                        continue
                    im1=img.copy()
                    im1.thumbnail(size=(300,300))
                    im1=im1.convert("RGB")
                    im1=ImageCms.applyTransform(im1,srgb_to_lab)
                    assert im1 is not None
                    
                    X = np.array(im1.get_flattened_data(),dtype=np.float64)
                    #X=np.array(im1,dtype=np.float32).reshape(-1,3)
                    X[:,0]/=2.55
                    kmeans = KMeans(n_clusters=K, random_state=0, n_init="auto").fit(X)
                    piksele=kmeans.cluster_centers_
                    piksele[:,0]*=2.55
                    piksele=piksele.astype(int)
                    waga=np.bincount(kmeans.labels_,minlength=K)/len(kmeans.labels_)
                    kolejnosc=np.argsort(-waga)
                    wagi.append(waga[kolejnosc])
                    palety_list.append(piksele[kolejnosc])
                    #piksele=piksele[np.argsort(piksele[:,0])]
                    continue
                    szerokosc_paska=int(img.width/K)
                    szerokosc_palety=szerokosc_paska*K
                    
                    im2=Image.new(im1.mode,size=(K,1))
                    im2.putdata([tuple(k) for k in piksele.tolist()])
                    im2=ImageCms.applyTransform(im2,lab_to_srgb)
                    assert im2 is not None
                    im2=im2.resize(size=(szerokosc_palety,img.height),resample=Image.Resampling.NEAREST)

                    im3=Image.new(img.mode,size=(img.width+szerokosc_palety, img.height))
                    im3.paste(img,(0,0))
                    im3.paste(im2,(img.width,0))
                    assert im3 is not None
                    nowa_sciezka = (Path(PHOTOS_FOLDER) / "nowe" / filename).with_suffix(".jpg")
                    im3.save(nowa_sciezka, quality=100)
    
    wagi=np.concatenate(wagi,axis=0)
    palety=np.concatenate(palety_list,axis=0).astype(np.float64)
    palety[:,0]/=2.55
    kmeans=KMeans(n_clusters=KOLORY,random_state=0,n_init="auto").fit(palety,sample_weight=wagi)
    kolory=kmeans.cluster_centers_.copy()
    kolory[:,0]*=2.55
    kolory=kolory.astype(int)
    
    palety_z_etykietami_kolorow=kmeans.predict(palety).reshape((-1,K))
    palety_z_wagami_kolorow=wagi.reshape((-1,K))
    
    histogramy=np.array([np.bincount(etykieta,weights=w,minlength=KOLORY) for etykieta,w in zip(palety_z_etykietami_kolorow,palety_z_wagami_kolorow)])

    histogramy_km=KMeans(n_clusters=LICZBA_PALET,random_state=0,n_init="auto").fit(histogramy)
    zbior_palet_cl=histogramy_km.cluster_centers_
    zbior_palet_lb=histogramy_km.labels_
    
    zbior_palet_cl=zbior_palet_cl[np.argsort(-np.bincount(zbior_palet_lb,minlength=LICZBA_PALET))]
    
    top_kolory=np.argsort(-zbior_palet_cl,axis=1)[:,:K]
    zbior_palet_cl=kolory[top_kolory].reshape((-1,3))
    
    im=Image.new(mode=im1.mode, size=(K,int(len(zbior_palet_cl)/K)))
    #im=Image.fromarray(np.uint8(zbior_palet_cl),mode=im1.mode)
    im.putdata([tuple(k) for k in zbior_palet_cl])
    im=ImageCms.applyTransform(im,lab_to_srgb)
    assert im is not None
    im.show()
    

if __name__ == "__main__":
    main()