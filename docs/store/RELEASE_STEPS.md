# Release 5.6.0 — what to do in Partner Center

These steps run on your PC, in your Microsoft account. The CI workflow builds the package.
It does not submit it, create a git tag, or publish a GitHub release.

Store listing: <https://apps.microsoft.com/detail/9n9j7flssfg8>
Product identity name: `ymmiah.AutoMotoAI`
Store ID: `9N9J7FLSSFG8`
App version: `5.6.0`
MSIX package version: `5.6.99.0` (stable slot, higher than `5.6.0-beta.N` which maps to `5.6.N.0`)

## 1. Confirm the pull request is green

Open the pull request into `main`. Wait until **Windows app** has finished.
Download the artifact named **`mewlith-msstore`**.

Inside it you should find:

- `Mewlith-5.6.0-Windows-x64.msixupload` — this is the file Partner Center accepts
- `Mewlith-5.6.0-Windows-x64.msix` — the unpacked package, for your own check
- `SHA256SUMS.txt`

Check the hash in PowerShell before you upload:

```powershell
Get-FileHash .\Mewlith-5.6.0-Windows-x64.msixupload -Algorithm SHA256
```

Compare it with the line for that file in `SHA256SUMS.txt`.

The workflow also uploads **`mewlith-windows`** (the `.exe` and `.msi` installers). Those
are for GitHub, not for Partner Center.

If the package was built without the repository variables, its identity is a placeholder and
Partner Center will reject it. The workflow needs these repository variables, copied from
Partner Center → your app → Product identity:

- `MSSTORE_IDENTITY_NAME` = `ymmiah.AutoMotoAI`
- `MSSTORE_PUBLISHER` = the `CN=...` string on that page
- `MSSTORE_PUBLISHER_DISPLAY_NAME` = `ymmiah` (exactly what Partner Center shows)
- (`MSSTORE_DISPLAY_NAME` is no longer read: the package always shows the name **Mewlith**, so reserve exactly "Mewlith" in Partner Center.)

Re-run the Windows app workflow after those variables are set if the artifact still shows the
placeholder publisher.

## 2. Partner Center

1. Sign in at <https://partner.microsoft.com/dashboard/apps-and-games/overview>.
2. Open **Mewlith**. The URL contains the Store ID `9N9J7FLSSFG8`.
3. If a submission is already in progress, finish or delete that draft first. Partner Center
   allows one open submission.
4. Click **Update** (or **Start submission** if this is the first package for this identity).
5. Open **Packages**.
6. Remove any older package that uses the same version `5.6.99.0` if one is already there.
   A new upload must be strictly higher than the newest package already published. `5.6.99.0`
   is higher than every `5.6.0-beta.N` package (`5.6.1.0` through `5.6.98.0`).
7. Upload **`Mewlith-5.6.0-Windows-x64.msixupload`**. Do not upload the loose `.msix`.
8. Set the availability to the markets you want. Leave device family as Desktop.
9. Open **Properties**. Category: Productivity. This app is a desktop app. Privacy policy URL:
   `https://github.com/ymmiah/AutoMotoAI/blob/main/docs/PRIVACY.md`.
10. Open **Age ratings**. Answer the questionnaire again if Microsoft asks. The app does not
    collect account data of its own when used in local mode.
11. Open **Pricing and availability**. Keep the price **Free**.
12. Open **Store listings** for en-GB (and any other language you list). Copy the description
    from `packaging/msstore/listing.md`. Add the screenshots from this release (chat, Settings
    → Offline AI, Help). The 1:1 and 9:16 images Microsoft asks for are described in
    `docs/WINDOWS-DISTRIBUTION.md`.
13. Read the submission notes. Leave **Submit to the Store** unpressed until you have checked
    the package version on the Packages page is `5.6.99.0` and the publisher is
    `ymmiah.AutoMotoAI`.
14. Press **Submit to the Store** only when you want certification to start. Certification is
    Microsoft's review, not something this repository can do.

A stable version tag sends the same `.msixupload` to Partner Center as a **draft** automatically,
if the Azure AD secrets are already in the repository. A manual workflow run with **store_upload**
ticked does the same (use it for a beta flight or a re-run). Neither presses Submit. Prefer the
upload above if those secrets are not set.

## 3. Git tag and GitHub release, after you approve

Do this yourself, from `main`, after the pull request is merged:

```powershell
git checkout main
git pull
git tag v5.6.0
git push origin v5.6.0
```

Pushing the tag runs the Windows workflow again and attaches installers to the GitHub release
for that tag. The draft text to paste into the release body is
[GITHUB_RELEASE_DRAFT.md](GITHUB_RELEASE_DRAFT.md).

After the release assets exist, put their SHA-256 into `scripts/install.ps1` and
`scripts/install.sh` for version `5.6.0`, and point `packaging/updater/beta.json` (or a new
stable updater file) at the new installer. Do not invent those hashes before the files exist.

The wheel the installers bundle is built in CI from this source. It is not published to PyPI
by the tag alone.

## 4. What this repository will not do

- It will not press Submit in Partner Center.
- It will not create the tag `v5.6.0` or a GitHub release.
- It will not put store passwords, Azure secrets, or signing keys in the source.

## 5. Automatic Store submissions (one-time setup, then every stable release)

Today the **Windows app** workflow builds the Store package on every release, but its
`store-upload` job only runs when five values exist: the secrets `AZURE_AD_TENANT_ID`,
`AZURE_AD_APPLICATION_CLIENT_ID`, `AZURE_AD_APPLICATION_SECRET`, `SELLER_ID` and the
variable `MSSTORE_PRODUCT_ID` (already set). Without the secrets it skips with a notice.
Once they are set, a stable tag (`vX.Y.Z`, no `-`) uploads the package to Partner Center
as a **draft** submission; you open it and press **Submit to the Store**.

Microsoft's rule: the first publication of the app must have been done by hand in Partner
Center (it was). After that the Store Developer CLI (`msstore`) can submit updates.

1. In Partner Center open **Account settings → Organization profile → Legal info** and copy
   the **Seller ID**.
2. Open **Account settings → Tenant administration**, associate your Microsoft Entra ID
   tenant if none is listed, and copy the **Tenant ID**.
3. In the same place, open **Microsoft Entra applications → Create Microsoft Entra
   application**, give it a name such as `mewlith-ci`, and give it the **Manager** role.
4. Open the new application and copy its **Client ID**, then choose **Add new key** and copy
   the **Client secret** straight away (it is shown once and expires; set a reminder).
5. In GitHub open **Settings → Secrets and variables → Actions → New repository secret** and
   add these four, pasting each value there (never in a chat or an issue):

```text
AZURE_AD_TENANT_ID
AZURE_AD_APPLICATION_CLIENT_ID
AZURE_AD_APPLICATION_SECRET
SELLER_ID
```

6. Check the repository variables still match Partner Center (**Product identity**):
   `MSSTORE_IDENTITY_NAME` = `ymmiah.AutoMotoAI`, `MSSTORE_PUBLISHER` = the `CN=...` string,
   `MSSTORE_PUBLISHER_DISPLAY_NAME` = the publisher display name shown there. The app name in
   the package is always **Mewlith** (reserve that name; the Store checks it against your reserved names).
7. Test it without a release: **Actions → Windows app → Run workflow**, tick **store_upload**.
   The job log should say `Uploaded as a draft`, and Partner Center shows a draft submission.

The workflow runs `msstore publish --noCommit`, so it never submits for certification by
itself. Fully hands-off submissions would mean dropping `--noCommit` in
`.github/workflows/desktop.yml`; that is a deliberate choice for the owner, not the default.

**Updates on the user's PC.** The Store updates installed copies by itself when the user has
automatic app updates on (the Windows default); a higher package version is all it needs
(stable releases use `X.Y.Z` mapped to `X.Y.(Z*100+99).0`, for example 5.6.2 is `5.6.299.0`).
The Store build never updates itself from GitHub.
