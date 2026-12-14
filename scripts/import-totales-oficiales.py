"""Snapshot de totales oficiales por departamento (escrutinio definitivo de la Corte Electoral).

La vista nacional a nivel departamento sumaba las zonas de cada shard por depto, y esas zonas solo
tienen los votos que se pudieron ubicar: quedaban afuera los observados (serie xZZ de cada depto) y
los circuitos de Montevideo sin geolocalizar. Eso subcontaba ~1-2% (FA 2024: 1.048.892 contra
1.071.826 oficiales). Este script trae los totales oficiales por depto y opción desde datos-uy
(tablas `corte.elecciones.votos_lema` y `corte.elecciones.totales`, verificadas con anclas
oficiales) y los deja en `data/oficial/totales-departamento.json`, que consume
`build-nacional-votes.py`.

Uso:  uv run --with polars python scripts/import-totales-oficiales.py [ruta-a-datos-uy]
      (por defecto ~/dev/datos-uy)

Cobertura: nacionales, internas 2009-2024 (Órgano Deliberativo Nacional = voto al lema), departamentales
(ámbito departamental), balotajes y referéndum LUC. Plebiscitos fuera: la Corte publica solo el Sí
y el "No" del mapa no tiene contraparte oficial por depto.
"""
import json, os, subprocess, sys, unicodedata
from datetime import date

import polars as pl

DATOSUY = os.path.expanduser(sys.argv[1] if len(sys.argv) > 1 else '~/dev/datos-uy')
TABLAS = f'{DATOSUY}/datos/publicado/tablas'
OUT = 'data/oficial/totales-departamento.json'

# lema_id de datos-uy → opcionId del mapa (solo los que difieren).
ALIAS_LEMA = {
    'los-trabajadores': 'de-los-trabajadores', 'gente': 'de-la-gente',
    'concertacion': 'de-la-concertacion', 'armonia': 'de-la-armonia',
}
# departamentales-2015 usa 'trabajadores' en el mapa. Un alias se aplica solo si el lema_id no es
# ya un opcionId del mapa en esa elección (en 2015 el mapa usa 'concertacion' tal cual).
ALIAS_POR_ELECCION = {'departamentales-2015': {'los-trabajadores': 'trabajadores'}}


def ids_mapa(eleccion):
    p = f'public/data/{eleccion}/_nacional/opciones.json'
    return {o['opcionId'] for o in json.load(open(p, encoding='utf-8'))['opciones']} if os.path.exists(p) else set()

LEMAS = {  # eleccion → ámbito de votos_lema
    **{f'nacionales-{a}': 'nacional' for a in (2009, 2014, 2019, 2024)},
    **{f'internas-{a}': 'nacional' for a in (2009, 2014, 2019, 2024)},
    **{f'departamentales-{a}': 'departamental' for a in (2010, 2015, 2020, 2025)},
}
CONCEPTOS = {  # eleccion del mapa → (eleccion en datos-uy, {concepto: opcionId})
    'balotaje-2009': ('balotaje-2009', {'mujica_astori': 'frente-amplio', 'lacalle_larranaga': 'nacional'}),
    'balotaje-2014': ('balotaje-2014', {'vazquez_sendic': 'frente-amplio', 'lacalle_pou_larranaga': 'nacional'}),
    'balotaje-2019': ('balotaje-2019', {'martinez_villar': 'frente-amplio', 'lacalle_pou_argimon': 'nacional'}),
    'balotaje-2024': ('balotaje-2024', {'orsi_cosse': 'frente-amplio', 'delgado_ripoll': 'nacional'}),
    'referendum-luc-2022': ('referendum-2022', {'si': 'si', 'no': 'no'}),
}


def slug(nombre):
    s = unicodedata.normalize('NFD', nombre).encode('ascii', 'ignore').decode()
    return s.lower().replace(' ', '_')


def main():
    import yaml
    cod = yaml.safe_load(open(f'{DATOSUY}/catalogo/codelists/departamento.yaml', encoding='utf-8'))['codigos']
    depto = {c['codigo']: slug(c['nombre']) for c in cod}
    vl = pl.read_parquet(f'{TABLAS}/corte.elecciones.votos_lema.parquet')
    tt = pl.read_parquet(f'{TABLAS}/corte.elecciones.totales.parquet')
    out, nombres = {}, {}
    for e, ambito in LEMAS.items():
        alias = {**ALIAS_LEMA, **ALIAS_POR_ELECCION.get(e, {})}
        ids = ids_mapa(e)
        a = lambda l: l if l in ids else alias.get(l, l)
        d = (vl.filter((pl.col('eleccion') == e) & (pl.col('ambito') == ambito))
               .group_by('departamento', 'lema_id').agg(pl.col('votos').sum(), pl.col('lema').first()))
        for r in d.iter_rows(named=True):
            if r['votos']:
                out.setdefault(e, {}).setdefault(depto[r['departamento']], {})[a(r['lema_id'])] = r['votos']
                nombres.setdefault(e, {})[a(r['lema_id'])] = r['lema']
    for e, (fuente, mapa) in CONCEPTOS.items():
        d = tt.filter((pl.col('eleccion') == fuente) & pl.col('concepto').is_in(list(mapa)) & pl.col('departamento').is_not_null())
        for r in d.iter_rows(named=True):
            out.setdefault(e, {}).setdefault(depto[r['departamento']], {})[mapa[r['concepto']]] = r['votos']
    for e, ds in out.items():
        assert len(ds) == 19, f'{e}: {len(ds)} deptos'
    rev = subprocess.run(['git', '-C', DATOSUY, 'rev-parse', '--short', 'HEAD'], capture_output=True, text=True).stdout.strip()
    doc = {'_fuente': 'Corte Electoral, escrutinio definitivo, vía datos-uy (corte.elecciones.votos_lema y '
                      f'corte.elecciones.totales), commit {rev}, importado {date.today().isoformat()}',
           'elecciones': {e: out[e] for e in sorted(out)},
           'nombres': nombres}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1, sort_keys=True)
    print(f'{OUT}: {len(out)} elecciones')


if __name__ == '__main__':
    main()
