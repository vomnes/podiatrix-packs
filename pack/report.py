"""The build report, as Markdown: job summary and release notes."""


def human(size: int) -> str:
    for unit in ('B', 'KB', 'MB', 'GB'):
        if size < 1024 or unit == 'GB':
            return f'{size:.0f} {unit}' if unit == 'B' else f'{size:.1f} {unit}'
        size /= 1024


def summary(title: str, manifest: dict, steps: list, mini: dict | None = None) -> str:
    s = manifest['stats']
    ok = all(c['ok'] for c in manifest['checks'])
    lines = [f'## {title} — {"✅ all checks passed" if ok else "❌ a check failed: not published"}', '',
             f'Built {manifest["built_at"]} · extent {manifest["extent"]["description"]}', '',
             '| File | On the phone | Download | sha256 |', '| --- | ---: | ---: | --- |']
    for f in manifest['files']:
        d = f.get('download', {})
        how = f' ({d["compression"]})' if d.get('compression') else ''
        lines.append(f'| `{f["name"]}` | {human(f["size"])} | {human(d.get("size", f["size"]))}{how} | '
                     f'`{f["sha256"][:16]}…` |')
    total = sum(f['size'] for f in manifest['files'])
    total_dl = sum(f.get('download', {}).get('size', f['size']) for f in manifest['files'])
    lines.append(f'| **total** | **{human(total)}** | **{human(total_dl)}** | |')
    lines += ['', '| Count | |', '| --- | ---: |']
    for key, label in (('addresses', 'addresses'), ('lieux_dits', 'lieux-dits'), ('nodes', 'graph nodes'),
                       ('edges', 'graph edges')):
        if key in s:
            lines.append(f'| {label} | {s[key]:,} |'.replace(',', ' '))
    if 'buffer_m' in manifest['extent']:
        lines.append(f'| band around the département | {manifest["extent"]["buffer_m"] / 1000:g} km |')
    if 'tiles_max_zoom' in s:
        lines.append(f'| max zoom of the tiles | {s["tiles_max_zoom"]} |')
    if 'departments_touching' in s:
        lines.append(f'| départements touching the extent | {", ".join(s["departments_touching"])} |')
    lines += ['', '| Check | | Details |', '| --- | --- | --- |']
    lines += [f'| {c["name"]} | {"✅" if c["ok"] else "❌"} | {c["details"]} |' for c in manifest['checks']]
    if mini:
        lines += ['', f'**Mini pack** ({mini["sector"]["name"]}): ' +
                  ', '.join(f'`{f["name"]}` {human(f["size"])} (download {human(f["download"]["size"])})'
                            for f in mini['files']) +
                  f' · {mini["stats"]["addresses"]:,} addresses, {mini["stats"]["nodes"]:,} nodes, '
                  f'{mini["stats"]["edges"]:,} edges'.replace(',', ' ')]
    total = sum(t for _, t in steps)
    lines += ['', f'**Duration** {total / 60:.1f} min: ' + ' · '.join(f'{name} {t / 60:.1f} min' for name, t in steps)]
    lines += ['', 'Sources: ' + ' · '.join(f'{src["name"]} ({src["licence"]})' for src in manifest['sources'])]
    return '\n'.join(lines) + '\n'
