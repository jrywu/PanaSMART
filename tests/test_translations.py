"""Every library feature key and option key has a name in each language."""
import json
import pathlib

from pypanasmart import features as feat

ROOT = pathlib.Path(__file__).parents[1] / 'custom_components/panasmart'
FILES = ['strings.json', 'translations/en.json', 'translations/zh-Hant.json']


def test_every_feature_is_translated():
    for name in FILES:
        entity = json.loads((ROOT / name).read_text())['entity']
        for table in feat.FEATURES.values():
            for f in table:
                entry = entity.get(f.platform, {}).get(f.key)
                assert entry and entry.get('name'), (name, f.platform, f.key)
                states = set((f.options or {}).values())
                if f.platform == 'select' and f.key == 'display':
                    states = set(feat.DISPLAY_LABELS.values())
                missing = states - set(entry.get('state', {}))
                assert not missing, (name, f.key, missing)
