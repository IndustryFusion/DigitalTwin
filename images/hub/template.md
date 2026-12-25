# {name}

{what}

It is one of the images of [IndustryFusion DigitalTwin](https://github.com/IndustryFusion/DigitalTwin), a platform that validates machine data against a semantic model in streaming. The platform's Helm charts install it; [helm/README.md](https://github.com/IndustryFusion/DigitalTwin/blob/main/helm/README.md) describes the installation.

**Documentation:** the [project manual](https://industryfusion.github.io/DigitalTwin/), one version per release.

**Source repository:** {source}

## Tags

| Tag | What it is |
|---|---|
| `v<version>` | A release. `v1.0.0` is the first official release of the platform. |
| `v<version>-rc<n>` | A release candidate, for testing a release before it is published, e.g. `v1.0.0-rc1`. |
| `nightly-<YYYY-MM-DD>` | A test build of that night, kept for 30 days. |
| `latest` | The newest release; never a release candidate. |
| `nightly` | The newest nightly, a test build. |

Use a release for an installation. All images of an installation have the same tag. The images are for `linux/amd64`.

## License

{main}{ours}

The image contains other software under licenses of its own, such as the packages of its base system. The directory `/licenses` in the image and its SBOM list them. To read the SBOM:

```bash
docker buildx imagetools inspect ibn40/{name}:<tag> --format '{{ json .SBOM }}'
```

## Source code

The source code of the packages whose license asks for it is in the image `ibn40/digitaltwin-sources:<tag>` ([on Docker Hub](https://hub.docker.com/r/ibn40/digitaltwin-sources)), with the same tag as this image. It holds files only and can't be run; copy them out with Docker:

```bash
id=$(docker create ibn40/digitaltwin-sources:<tag> none)
docker cp "$id":/sources/index.json .    # every package: images, version, license, files
docker cp "$id":/sources/deb/bash .      # one package's source, by its path in index.json
docker rm "$id"
```

For an image pulled as `latest`, `/licenses/README.md` in the image names the tag.

## Help

Questions and problems: [open an issue](https://github.com/IndustryFusion/DigitalTwin/issues).
