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
  pname = "photocraft";
  version = "0.24.1";
  doCheck = false;
  inherit src;

  cargoLock = {
    lockFile = "${src}/Cargo.lock";
    outputHashes = {
      #       "craft-0.1.0" = "sha256-P1c2vKmJXPSOgt18QSevJzujSgU65Zm8OWx7mGYETTQ=";
      "craft-ai-agents-0.1.0" = "sha256-d/tJzTJVVDsVtBvpILMF3+eEDGTt9BEp71b2bB8cn7Q=";
      #       "craft-media-0.1.0" = lib.fakeHash;
      #       "craft-pdf-0.1.0" = lib.fakeHash;
      #       "craft-fonts-build-0.1.0" = lib.fakeHash;
      #       "craft-web-api-0.1.0" = lib.fakeHash;
      "craft-winprint-gdi-0.1.0" = "sha256-HGJ4iAWJxBVXc9bSitSSOma2nqn35KgWs2ATHUyjX1E=";
      "ecolor-0.37.0" = "sha256-AzMMRWNaD+boUDLv/sBy+lBA4PJurUp08Cyb6oRlQ2A=";
      "vectorcraft-geom-0.18.0" = "sha256-bX2yTI2K4Xk4YNoNcS2WxyjJyp09iVtEJlqV37fVytM=";
      "winit-0.30.13" = "sha256-5HtewXYEtMUU95mJR5INbRBVqNNzU+bPsmhhjn3Iy6Q=";
      "winprint-0.2.1" = "sha256-32t8uIEiUHUzUYu4JowjFG8/CMvvFCdRgxd6mDBv0W4=";
      "craft-affinity-0.1.0" = "sha256-P1c2vKmJXPSOgt18QSevJzujSgU65Zm8OWx7mGYETTQ=";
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
    "photocraft"
  ];

  meta = with lib; {
    description = "Cleanroom photo editor implementation";
    license = with licenses; [
      asl20
      mit
    ];
    mainProgram = "photocraft";
  };

  postFixup = ''
    wrapProgram $out/bin/photocraft \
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
    sed -i \
      -e '/^egui_demo_lib = .*storytold\/egui\.git/d' \
      -e '/^egui_inspection = .*storytold\/egui\.git/d' \
      -e '/^egui_system_font_provider = .*storytold\/egui\.git/d' \
      -e '/^hayro-cmap = .*storytold\/craft-libs/d' \
      -e '/^hayro-postscript = .*storytold\/craft-libs/d' \
      -e '/^krilla = .*storytold\/craft-libs/d' \
      Cargo.toml
  '';
}
