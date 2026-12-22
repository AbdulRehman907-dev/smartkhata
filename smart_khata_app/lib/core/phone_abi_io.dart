import 'dart:ffi';

/// The Android phone type the app runs on, as Android names it ("arm64-v8a"); null when unknown.
String? phoneAbi() {
  switch (Abi.current()) {
    case Abi.androidArm64:
      return 'arm64-v8a';
    case Abi.androidArm:
      return 'armeabi-v7a';
    case Abi.androidX64:
      return 'x86_64';
    default:
      return null;
  }
}
