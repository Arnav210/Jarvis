# Vendored terminal display (Linux Lab)

The training page's Linux Lab draws its terminal with xterm.js. These files are
copied unchanged from the npm packages below, except that the trailing
`//# sourceMappingURL=` comment is removed because the source maps are not
vendored. Both packages are MIT licensed; see `LICENSE`.

| File | Package | Version | npm integrity (sha512) |
|------|---------|---------|------------------------|
| xterm.js, xterm.css | @xterm/xterm | 5.5.0 | `sha512-hqJHYaQb5OptNunnyAnkHyM8aCjZ1MEIDTQu1iIbbTD/xops91NB5yq1ZK/dC2JDbVWtF23zUtl9JE2NqwT87A==` |
| addon-fit.js | @xterm/addon-fit | 0.10.0 | `sha512-UFYkDm4HUahf2lnEyHvio51TNGiLK66mqP2JoATy7hRZeXaGMRDr00JiSF7m63vR5WKATF605yEggJKsw0JpMQ==` |

To update, download the package tarballs from the npm registry, check their
integrity against `npm view <package>@<version> dist.integrity`, and copy the
same files. The page loads them from /static/vendor/xterm/.
