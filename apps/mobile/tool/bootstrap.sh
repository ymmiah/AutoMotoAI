#!/usr/bin/env bash
# Generates the Android + iOS platform folders and applies Mewlith's permissions.
# Run from apps/mobile with the Flutter SDK installed (Xcode needed for iOS builds).
set -euo pipefail
cd "$(dirname "$0")/.."
flutter create --org com.ymmiah --project-name mewlith_mobile --platforms=android,ios .
flutter pub get

# Android: allow plain-HTTP to your own LAN server (Mewlith runs on your PC).
MANIFEST=android/app/src/main/AndroidManifest.xml
grep -q usesCleartextTraffic "$MANIFEST" || \
  perl -0pi -e 's/<application/<application android:usesCleartextTraffic="true"/' "$MANIFEST"
grep -q "android.permission.INTERNET" "$MANIFEST" || \
  perl -0pi -e 's/(\s*)<application/$1<uses-permission android:name="android.permission.INTERNET"\/>$1<application/' "$MANIFEST"

# iOS: camera/photos usage strings + local-network HTTP for the Mewlith server.
PLIST=ios/Runner/Info.plist
if [ -f "$PLIST" ] && command -v /usr/libexec/PlistBuddy >/dev/null; then
  PB=/usr/libexec/PlistBuddy
  $PB -c "Add :NSCameraUsageDescription string 'Snap a photo for AutoMoto to read or explain.'" "$PLIST" 2>/dev/null || true
  $PB -c "Add :NSPhotoLibraryUsageDescription string 'Pick an image for AutoMoto to read or explain.'" "$PLIST" 2>/dev/null || true
  $PB -c "Add :NSLocalNetworkUsageDescription string 'Connect to your Mewlith server on this network.'" "$PLIST" 2>/dev/null || true
  $PB -c "Add :NSAppTransportSecurity dict" "$PLIST" 2>/dev/null || true
  $PB -c "Add :NSAppTransportSecurity:NSAllowsLocalNetworking bool true" "$PLIST" 2>/dev/null || true
else
  echo "Not on macOS: add NSCameraUsageDescription, NSPhotoLibraryUsageDescription and"
  echo "NSAppTransportSecurity > NSAllowsLocalNetworking to ios/Runner/Info.plist before building iOS."
fi
# App icons from the Mewlith brand pack (made by packaging/branding/generate.py).
ICONS=assets/launcher
for d in mdpi hdpi xhdpi xxhdpi xxxhdpi; do
  [ -f "$ICONS/android-ic_launcher-$d.png" ] && [ -d "android/app/src/main/res/mipmap-$d" ] && \
    cp "$ICONS/android-ic_launcher-$d.png" "android/app/src/main/res/mipmap-$d/ic_launcher.png"
done
APPICON=ios/Runner/Assets.xcassets/AppIcon.appiconset
if [ -d "$APPICON" ] && command -v sips >/dev/null; then
  for f in "$APPICON"/*.png; do  # same file names and sizes flutter created, redrawn from the 1024 px icon
    px="$(sips -g pixelWidth "$f" | awk '/pixelWidth/ {print $2}')"
    [ -n "$px" ] && sips -z "$px" "$px" "$ICONS/ios-AppIcon-1024.png" --out "$f" >/dev/null
  done
fi

echo "Ready: flutter run   (Android)   ·   open ios/Runner.xcworkspace   (iOS)"
