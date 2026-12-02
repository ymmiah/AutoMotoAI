# Detect the project (never assume)

Before fixing, releasing or deploying anything, learn the project from its files. Read; do not run project code to find out. Write a short project card and keep it for the rest of the task.

## 1. Host and CI provider

| File or folder | CI / host |
|---|---|
| `.github/workflows/*.yml` | GitHub Actions (`gh` CLI) |
| `.gitlab-ci.yml` | GitLab CI (`glab` CLI) |
| `.circleci/config.yml` | CircleCI |
| `azure-pipelines.yml` | Azure Pipelines |
| `bitbucket-pipelines.yml` | Bitbucket Pipelines |
| `Jenkinsfile` | Jenkins |
| `.buildkite/` | Buildkite |
| `.travis.yml` | Travis CI |
| `.woodpecker.yml`, `.drone.yml` | Woodpecker / Drone |
| `cloudbuild.yaml` | Google Cloud Build |
| `git remote -v` | where the repo lives (github.com, gitlab.com, self-hosted) |

For each workflow, note: triggers (`on:` push, pull_request, tag, schedule, workflow_dispatch), jobs, runners / OS matrix, required secrets (`secrets.X`) and variables (`vars.X`), and `permissions:`.

## 2. Languages and package managers

| Manifest / lockfile | Ecosystem | Install | Test | Lint / types |
|---|---|---|---|---|
| `pyproject.toml`, `requirements*.txt`, `setup.py`, `uv.lock`, `poetry.lock` | Python | `pip install -e ".[dev]"` / `uv sync` / `poetry install` | `pytest -q` | `ruff check .`, `mypy` |
| `package.json` + `package-lock.json` / `pnpm-lock.yaml` / `yarn.lock` / `bun.lockb` | JS / TS | `npm ci` / `pnpm i --frozen-lockfile` / `yarn --immutable` | `npm test` | `npm run lint`, `npx tsc --noEmit` |
| `Cargo.toml`, `Cargo.lock` | Rust | `cargo fetch` | `cargo test --locked` | `cargo clippy --all-targets -- -D warnings`, `cargo fmt --check` |
| `go.mod`, `go.sum` | Go | `go mod download` | `go test ./...` | `go vet ./...`, `golangci-lint run` |
| `pom.xml` / `build.gradle(.kts)` | JVM | `./mvnw -B verify` / `./gradlew build` | same | checkstyle / ktlint / detekt |
| `*.csproj`, `*.sln`, `global.json` | .NET | `dotnet restore` | `dotnet test` | `dotnet format --verify-no-changes` |
| `Gemfile`, `Gemfile.lock` | Ruby | `bundle install` | `bundle exec rspec` / `rake test` | `rubocop` |
| `composer.json` | PHP | `composer install` | `vendor/bin/phpunit` | `phpstan`, `php -l` |
| `pubspec.yaml` | Dart / Flutter | `flutter pub get` | `flutter test` | `flutter analyze` |
| `Package.swift`, `*.xcodeproj` | Swift / Apple | `swift build` | `swift test` / `xcodebuild test` | `swiftlint` |
| `mix.exs` | Elixir | `mix deps.get` | `mix test` | `mix format --check-formatted`, `credo` |
| `CMakeLists.txt`, `Makefile`, `meson.build` | C / C++ | `cmake -B build` | `ctest --test-dir build` | `clang-tidy` |
| `Dockerfile`, `compose.yaml` | containers | `docker build .` | compose smoke | `hadolint` |
| `*.tf`, `Chart.yaml`, k8s YAML | infra | `terraform init` | `terraform plan` | `terraform validate`, `tflint` |

Always prefer the exact commands the CI file runs over the table: CI is the source of truth. Check language versions in `.python-version`, `.nvmrc`, `.tool-versions`, `rust-toolchain.toml`, `global.json`, `go.mod` and the CI matrix.

## 3. Release and deploy targets

| Evidence | Target |
|---|---|
| `on: push: tags:` / `release:` in a workflow | tag-driven release |
| `pypa/gh-action-pypi-publish`, `twine`, `id-token: write` | PyPI (trusted publishing if no token secret) |
| `npm publish`, `"publishConfig"` | npm |
| `cargo publish` | crates.io |
| `dotnet nuget push` | NuGet |
| `docker/build-push-action`, `ghcr.io` | container registry |
| `vsce`, `ovsx` | VS Code Marketplace / Open VSX |
| `tauri.conf.json`, `electron-builder.yml`, `*.wxs`, `*.iss`, `.nsi` | desktop installers |
| `Package.appxmanifest`, `msstore`, MSIX scripts | Microsoft Store |
| `android/app/build.gradle` + `fastlane/`, `.aab` | Google Play |
| `ios/`, `*.xcodeproj`, `ExportOptions.plist`, `fastlane/` | App Store / TestFlight |
| `winget/` manifests, `Formula/*.rb`, `snapcraft.yaml`, `flatpak` | package managers |
| `render.yaml`, `vercel.json`, `netlify.toml`, `fly.toml`, `app.yaml`, `Procfile`, `railway.json` | hosting platform |
| `mkdocs.yml`, `docusaurus.config.*`, `gh-pages` workflow | docs site |

Find where the version lives: every manifest that carries it (`pyproject.toml`, `package.json`, `Cargo.toml`, app configs, mobile `pubspec.yaml` / `build.gradle` / Info.plist) and any installer or update-feed files.

## 4. Repo rules

Read `README`, `CONTRIBUTING`, `SECURITY.md`, `CODEOWNERS`, `LICENSE`, `.github/dependabot.yml` / `renovate.json`, PR templates. They override the defaults in this skill (commit sign-off, branch names, licence headers, test commands).

## Project card (write this down)

```
Project: <name>     Host: <github.com/owner/repo>     Default branch: <main>
CI: <provider> - workflows: <names>; required secrets: <names only>
Ecosystems: <python 3.12 (pytest, ruff)>, <node 20 (npm)>
Version lives in: <files>
Release: <tag v*.*.* -> workflow X>     Deploy targets: <list>
Rules: <DCO sign-off, conventional commits, licence>
Unknowns: <what you could not determine>
```
