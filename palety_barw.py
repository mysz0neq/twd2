import os
from PIL import Image, ImageCms, ExifTags
from sklearn.cluster import KMeans
from pathlib import Path
import numpy as np
from tqdm import tqdm

K1=16 #liczba kolorów w palecie bazowej
K2=8 #liczba kolorów w palecie z ostatecznego zbioru palet (dla K2>K1 wyniki są bezużyteczne)
KOLORY=32 #liczba kolorów po kwantyzacji
LICZBA_PALET=4 #liczba znajdowanych palet w zbiorze
ZAPISZ_PODGLAD_PALET=False #zapisuje zdjecia sklejone z ich paletą barw w folderze /nowe 
POMIN_SCREENSHOTY=True
LOGUJ_POMINIETE=False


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
PHOTOS_FOLDER = "/Users/szymon/Pictures/zdjecia"
#PHOTOS_FOLDER='/Users/szymon/Documents/Nowy folder (8)'
DEST_FOLDER="/Users/szymon/Downloads/folder bez nazwy 2"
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

    print(f"Skanowanie folderu: {PHOTOS_FOLDER}")
    c=0
    palety_list=[]
    wagi=[]
    for root, _, files in os.walk(PHOTOS_FOLDER):
        if Path(root).name == "nowe":
            continue
        for filename in tqdm(files, 
                             bar_format=f"{"\033[35m"}{root:.60}{"\033[0m"} | {{percentage:3.0f}}% |{"\033[32m"}{{bar}}{"\033[0m"}| {{n_fmt}}/{{total_fmt}} [{{elapsed}}<{{remaining}}]",
                             ascii=" =",
                             ncols=120):
            if filename.startswith("._"): 
                continue
            ext = os.path.splitext(filename)[1].lower()
            if ext in VALID_EXTENSIONS:
                filepath = os.path.join(root, filename)
                try:
                    with Image.open(filepath) as img:
                        if POMIN_SCREENSHOTY and is_screenshot(img,filename):
                            if LOGUJ_POMINIETE: tqdm.write(f"Pominięto '{filename}' - zrzut ekranu")
                            c+=1
                            continue
                        im1=img.copy()
                        im1.thumbnail(size=(300,300))
                        im1=im1.convert("RGB")
                        im1=ImageCms.applyTransform(im1,srgb_to_lab)
                        assert im1 is not None
                        
                        X = np.array(im1.get_flattened_data(),dtype=np.float64)
                        X[:,0]/=2.55
                        kmeans = KMeans(n_clusters=K1, random_state=0, n_init="auto").fit(X)
                        piksele=kmeans.cluster_centers_
                        piksele[:,0]*=2.55
                        piksele=piksele.astype(int)
                        waga=np.bincount(kmeans.labels_,minlength=K1)/len(kmeans.labels_)
                        kolejnosc=np.argsort(-waga)
                        wagi.append(waga[kolejnosc])
                        palety_list.append(piksele[kolejnosc])
                        if ZAPISZ_PODGLAD_PALET:
                            szerokosc_paska=int(img.width/K1)
                            szerokosc_palety=szerokosc_paska*K1
                            
                            im2=Image.new(im1.mode,size=(K1,1))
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
                except Exception as e:
                    if LOGUJ_POMINIETE: tqdm.write(f"Pominięto '{filename}' - {"\033[31m"}BŁĄD{"\033[0m"} - {e}")
                    c+=1
            else:
                if LOGUJ_POMINIETE: tqdm.write(f"Pominięto '{filename}' - nieobsługiwane rozszerzenie")
                c+=1
    
    print("-"*30,
        f"Przetworzonych plików: {len(palety_list):8d}",
        f"Pominiętych plików:    {c:8d}",
        "-"*30,sep="\n")
    print("Tworzenie słownika kolorów...")
    wagi=np.concatenate(wagi,axis=0)
    palety=np.concatenate(palety_list,axis=0).astype(np.float64)
    palety[:,0]/=2.55
    kmeans=KMeans(n_clusters=KOLORY,random_state=0,n_init="auto").fit(palety,sample_weight=wagi)
    print("Klasteryzacja palet barw...")
    kolory=kmeans.cluster_centers_.copy()
    kolory[:,0]*=2.55
    kolory=kolory.astype(int)
    
    palety_z_etykietami_kolorow=kmeans.predict(palety).reshape((-1,K1))
    palety_z_wagami_kolorow=wagi.reshape((-1,K1))
    
    histogramy=np.array([np.bincount(etykieta,weights=w,minlength=KOLORY) for etykieta,w in zip(palety_z_etykietami_kolorow,palety_z_wagami_kolorow)])

    histogramy_km=KMeans(n_clusters=LICZBA_PALET,random_state=0,n_init="auto").fit(histogramy)
    zbior_palet_cl=histogramy_km.cluster_centers_
    zbior_palet_lb=histogramy_km.labels_
    
    zbior_palet_cl=zbior_palet_cl[np.argsort(-np.bincount(zbior_palet_lb,minlength=LICZBA_PALET))]
    
    top_kolory=np.argsort(-zbior_palet_cl,axis=1)[:,:K2]
    zbior_palet_cl=kolory[top_kolory].reshape((-1,3))
    
    if DEST_FOLDER:
        np.savetxt(os.path.join(DEST_FOLDER,"palety.csv"),X=np.transpose(kolory[top_kolory],axes=[0,2,1]).reshape((3*LICZBA_PALET,K2)),delimiter=",",header=(','.join([str(i) for i in range(K2)])))
    
    print("Zakończono sukcesem.")
    im=Image.new(mode="LAB", size=(K2,LICZBA_PALET))
    im.putdata([tuple(k) for k in zbior_palet_cl])
    im=ImageCms.applyTransform(im,lab_to_srgb)
    assert im is not None
    im.show()
    

if __name__ == "__main__":
    main()