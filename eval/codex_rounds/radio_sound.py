"""Create the original seven-second sound used for the radio brief."""
from pathlib import Path
import argparse
import wave

import numpy as np


def write(path):
    rate = 48000
    stereo = np.zeros((rate*7, 2))
    for pos, note in enumerate((62, 69, 74, 77, 71, 69, 64, 67, 74, 76, 81, 76, 69)):
        t = np.arange(stereo.shape[0] - pos*rate//2) / rate
        phase = 2*np.pi*440*2**((note-69)/12)*t
        key = (1-np.exp(-t*110))*np.exp(-t*3.5)*(np.sin(phase)+.28*np.sin(phase*2)+.17*np.sin(phase*3.01))
        amp = .27 + .12*(pos%4 == 0)
        pan = .16*np.sin(pos*1.1)
        stereo[-len(t):] += amp*key[:,None]*[1+pan,1-pan]
    stereo[-rate//4:] *= np.linspace(1,0,rate//4)[:,None]
    with path.open("xb") as f, wave.open(f,"wb") as w:
        w.setparams((2,2,rate,len(stereo),"NONE","NONE"))
        w.writeframes(np.round(stereo.clip(-1,1)*32767).astype("<i2").tobytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    write(parser.parse_args().destination)
