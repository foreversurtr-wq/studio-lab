# Contributing to Studio Lab

Start with a question a viewer or editor can answer. Identify the shot, the variable you changed, the control and one condition where the result might fail. Include the relevant frame or sample numbers. Separate measurements from viewing judgments.

## Local checks

Use a Python 3.10+ environment with the dependencies in [requirements.txt](requirements.txt). The full suite uses Git, a recent FFmpeg with libx264, FFprobe and Blender 5.2. See [setup](README.md#运行与验证).

```sh
python3 -B tools/public_index_bench.py --test
python3 -B tools/check_studio.py
python3 -B tools/release_audit.py --strict
```

Run the smallest relevant bench during development. For lighting changes also run `python3 -B tools/check_lighting.py`. Keep each T heading, blank line, metadata line and following blank line together. Preserve existing IDs and search rankings.

## Pull requests

- Keep the change focused. List commands run, skipped hardware checks and known differences.
- Link to tracked sources. Describe locally generated media with inline paths. Leave caches, machine settings and transient renders out of Git.
- Include provenance, permission, attribution and a SHA-256 for each new media file. See the [asset rules](collections/assets/README.md). Register original previews in the [originals manifest](collections/assets/cards/studio_lab_originals.json).
- Submit only material you are entitled to contribute under the [MIT license](LICENSE). Follow the [security policy](SECURITY.md) for sensitive reports.
