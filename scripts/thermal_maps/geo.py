"""Small dependency-free WGS84/UTM32N helpers for the Sardinia grid."""
import math

_A = 6378137.0
_F = 1 / 298.257223563
_K0 = 0.9996
_E2 = _F * (2 - _F)
_EP2 = _E2 / (1 - _E2)


def forward(lon: float, lat: float) -> tuple[float, float]:
    lon0 = math.radians(9.0)
    latr, lonr = math.radians(lat), math.radians(lon)
    n = _A / math.sqrt(1 - _E2 * math.sin(latr) ** 2)
    t = math.tan(latr) ** 2
    c = _EP2 * math.cos(latr) ** 2
    aa = math.cos(latr) * (lonr - lon0)
    m = _A * ((1 - _E2 / 4 - 3 * _E2**2 / 64 - 5 * _E2**3 / 256) * latr
        - (3 * _E2 / 8 + 3 * _E2**2 / 32 + 45 * _E2**3 / 1024) * math.sin(2 * latr)
        + (15 * _E2**2 / 256 + 45 * _E2**3 / 1024) * math.sin(4 * latr)
        - (35 * _E2**3 / 3072) * math.sin(6 * latr))
    x = 500000 + _K0 * n * (aa + (1 - t + c) * aa**3 / 6 + (5 - 18*t + t*t + 72*c - 58*_EP2) * aa**5 / 120)
    y = _K0 * (m + n * math.tan(latr) * (aa**2 / 2 + (5 - t + 9*c + 4*c*c) * aa**4 / 24
        + (61 - 58*t + t*t + 600*c - 330*_EP2) * aa**6 / 720))
    return x, y


def inverse(x: float, y: float) -> tuple[float, float]:
    x -= 500000
    m = y / _K0
    mu = m / (_A * (1 - _E2/4 - 3*_E2**2/64 - 5*_E2**3/256))
    e1 = (1 - math.sqrt(1-_E2)) / (1 + math.sqrt(1-_E2))
    j1 = 3*e1/2 - 27*e1**3/32
    j2 = 21*e1**2/16 - 55*e1**4/32
    j3 = 151*e1**3/96
    j4 = 1097*e1**4/512
    fp = mu + j1*math.sin(2*mu) + j2*math.sin(4*mu) + j3*math.sin(6*mu) + j4*math.sin(8*mu)
    c1 = _EP2 * math.cos(fp)**2
    t1 = math.tan(fp)**2
    n1 = _A / math.sqrt(1-_E2*math.sin(fp)**2)
    r1 = _A*(1-_E2) / (1-_E2*math.sin(fp)**2)**1.5
    d = x/(n1*_K0)
    lat = fp - (n1*math.tan(fp)/r1) * (d*d/2 - (5+3*t1+10*c1-4*c1*c1-9*_EP2)*d**4/24
        + (61+90*t1+298*c1+45*t1*t1-252*_EP2-3*c1*c1)*d**6/720)
    lon = math.radians(9) + (d - (1+2*t1+c1)*d**3/6 + (5-2*c1+28*t1-3*c1*c1+8*_EP2+24*t1*t1)*d**5/120)/math.cos(fp)
    return math.degrees(lon), math.degrees(lat)
