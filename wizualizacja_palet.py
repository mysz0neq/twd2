import matplotlib.pyplot as plt
from PIL import Image, ImageCms
import numpy as np

SCIEZKA_PALET="/Users/szymon/Downloads/folder bez nazwy 2/palety.csv"
OWNER_NAME="Szymon"

srgb_profile = ImageCms.createProfile(colorSpace="sRGB")
lab_profile = ImageCms.createProfile(colorSpace="LAB")

lab_to_srgb=ImageCms.buildTransformFromOpenProfiles(inputProfile=lab_profile, 
                                                    outputProfile=srgb_profile, 
                                                    inMode="LAB", 
                                                    outMode="RGB")

def main():
    palety=np.loadtxt(SCIEZKA_PALET,delimiter=",").astype(int)
    w1,K2=palety.shape
    LICZBA_PALET=int(w1/3)
    
    palety=palety.reshape(LICZBA_PALET,3,K2).transpose([0,2,1])
    
    obrazy=[]
    
    for i in range(LICZBA_PALET):
        img=Image.new(mode="LAB",size=(K2,1))
        img.putdata([tuple(k) for k in palety[i]])
        img=ImageCms.applyTransform(img,lab_to_srgb)
        assert img is not None
        img=img.resize((K2,K2))
        obrazy.append(img)
    
    liczba_rzedow=int(np.sqrt(LICZBA_PALET))
    liczba_kolumn=int(LICZBA_PALET/liczba_rzedow)
    fig,ax=plt.subplots(ncols=liczba_kolumn,nrows=liczba_rzedow)
    fig.suptitle(f"{OWNER_NAME}",fontsize=14,weight="bold")
    for i in range(liczba_rzedow):
        for j in range(liczba_kolumn):
            wykres=ax[i][j]
            wykres.imshow(obrazy[i*liczba_kolumn+j])
            wykres.axis("off")
            wykres.set_title(f"Paleta {i*liczba_kolumn+j+1}.")
    plt.show()
        
if __name__=="__main__":
    main()