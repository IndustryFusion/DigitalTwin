# {name}

{what}

**Documentation:** the [project manual](https://industryfusion.github.io/DigitalTwin/), one version per release.

## How to get a package's source

The image holds files only and can't be run; copy them out with Docker:

```bash
id=$(docker create ibn40/digitaltwin-sources:<tag> none)
docker cp "$id":/sources/index.json .    # every package: images, version, license, files
docker cp "$id":/sources/deb/bash .      # one package's source, by its path in index.json
docker rm "$id"
```

`<tag>` is the tag of the image whose sources you want: a release, `v<version>`, a release candidate, `v<version>-rc<n>`, or a nightly, `nightly-<YYYY-MM-DD>`. For an image pulled as `latest`, `/licenses/README.md` in that image names the tag.

A source image is kept as long as the images of the same tag.

## License

Every source file is under the license of its package, which `index.json` names. The source code of the platform's own components is in the [repository](https://github.com/IndustryFusion/DigitalTwin), under the [Apache License 2.0](https://github.com/IndustryFusion/DigitalTwin/blob/main/LICENSE).

## Help

Questions and problems: [open an issue](https://github.com/IndustryFusion/DigitalTwin/issues).
