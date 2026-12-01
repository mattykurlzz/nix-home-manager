{
  lib,
  src,
  rustPlatform,
  pkg-config,
  alsa-lib,
  makeWrapper,
  libxkbcommon,
  wayland,
  libGL,
  vulkan-loader,
  libx11,
  libxcursor,
  libxrandr,
  libxi,
}:

rustPlatform.buildRustPackage {
  pname = "gridcraft";
  version = "0.11.1";
  doCheck = false;
  inherit src;

  cargoLock = {
    lockFile = "${src}/Cargo.lock";
    outputHashes = {
#       "craft-media-0.1.0" = "sha256-JfBkl7/RX3Fn1nCn0bpKsvtFhb8CVfOtkHp/ISuXc00=";
#       "craft-pdf-0.1.0" = "sha256-d2HCOcxfiR1i8rw0wjW/uf9svHzeCH3bTVPYJYlwrFU=";
        "craft-fonts-build-0.1.0" = "sha256-BD+uNOEutI9lGz1sWcdOBC4+VgT/7HlwpWGY73ZiGxs=";
        "craft-web-api-0.1.0" = "sha256-HB6oIO8qOj1t36/9yuXNssdHMMiVeJdidnm/uSFaFps=";
        "craft-winprint-gdi-0.1.0" = "sha256-HGJ4iAWJxBVXc9bSitSSOma2nqn35KgWs2ATHUyjX1E=";
        "ecolor-0.37.0" = "sha256-xzgBk6K1X/MZ8WUlIdy+r/0cf1FDkhJJuwQHZX+WY9U=";
        "winit-0.30.13" = "sha256-+67bk7cqhM5VHqROL3PeghmhKJvlPIxhU73ay45vaxw=";
        "winprint-0.2.1" = "sha256-RfhnAfv5CquYhaO9TOMg80U/ukgCySuJ0aP6SwaVT/4=";
    };
  };

  nativeBuildInputs = [
    pkg-config
    makeWrapper
  ];

  buildInputs = [
    alsa-lib
    libxkbcommon
    wayland
    libGL
    vulkan-loader
    libx11
    libxcursor
    libxrandr
    libxi
  ];

  cargoBuildFlags = [
    "-p"
    "gridcraft"
  ];

  meta = with lib; {
    description = "Cleanroom spreadsheet implementation";
    license = with licenses; [
      asl20
      mit
    ];
    mainProgram = "gridcraft";
  };

  postFixup = ''
    wrapProgram $out/bin/gridcraft \
      --prefix LD_LIBRARY_PATH : ${
        lib.makeLibraryPath [
          alsa-lib
          libxkbcommon
          wayland
          libGL
          vulkan-loader
          libx11
          libxcursor
          libxrandr
          libxi
        ]
      }
  '';

  postPatch = ''
    sed -i '/storytold\/egui/d' Cargo.toml
  '';
}
