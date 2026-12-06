"""Provider-independent Turkish names and explicit Istanbul administrative context."""
import re
import unicodedata

DISTRICTS = ('Adalar Arnavutköy Ataşehir Avcılar Bağcılar Bahçelievler Bakırköy Başakşehir '
             'Bayrampaşa Beşiktaş Beykoz Beylikdüzü Beyoğlu Büyükçekmece Çatalca Çekmeköy '
             'Esenler Esenyurt Eyüpsultan Fatih Gaziosmanpaşa Güngören Kadıköy Kağıthane '
             'Kartal Küçükçekmece Maltepe Pendik Sancaktepe Sarıyer Silivri Sultanbeyli '
             'Sultangazi Şile Şişli Tuzla Ümraniye Üsküdar Zeytinburnu').split()


def normalize(value: str) -> str:
    value = value.casefold().replace('ı', 'i')
    value = unicodedata.normalize('NFKD', value)
    return re.sub(r'[^a-z0-9]+', '', ''.join(c for c in value if not unicodedata.combining(c)))


def districts_in(value: str) -> list[str]:
    words = {normalize(w) for w in re.findall(r"[\w]+", value)}
    suffixes = ('', 'de', 'da', 'den', 'dan', 'te', 'ta', 'ten', 'tan', 'ilcesi', 'ilcesinde')
    return [district for district in DISTRICTS if any(normalize(district) + suffix in words for suffix in suffixes)]


def district_in(value: str) -> str | None:
    matches = districts_in(value)
    return matches[0] if len(matches) == 1 else None


def in_istanbul(candidate) -> bool:
    if candidate.region:
        return normalize(candidate.region) in {'istanbul', 'ib', 'tr34', '34'}
    label = candidate.address_label or ''
    parts = {normalize(p.strip()) for p in label.split(',')}
    return bool(parts & {'istanbul', 'ib', 'tr34'})


def same_region(candidate, area: str) -> bool:
    district = district_in(area)
    if not district:
        return in_istanbul(candidate)
    if candidate.district:
        return in_istanbul(candidate) and normalize(candidate.district) == normalize(district)
    return in_istanbul(candidate) and any(normalize(p) == normalize(district) for p in (candidate.address_label or '').split(','))
