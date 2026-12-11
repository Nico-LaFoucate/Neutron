# Neutron for Nix: the CLI (`neutron`), Mud Hut (`mudhut`) and Collider (`neutron-collider`), as released on GitHub.
#
# Our released files are fetched unchanged (sources.json pins each by sha256) and every command runs inside ONE FHS
# environment with 64-bit and 32-bit libraries (buildFHSEnv, the way nixpkgs packages Steam, Bottles, Lutris and
# Heroic). The neutron-wine runtime that `neutron setup` downloads into the home folder is a normal Linux build
# (interpreters /lib64/ld-linux-x86-64.so.2 and /lib/ld-linux.so.2): it runs unmodified inside that environment.
# Not fetched or bundled here: the runtime, Microsoft's components, Adobe's files.
#
# The marker share/neutron/packaged.json (from ../packaged.json) puts the CLI in packaged mode: setup/update leave the
# CLI, Mud Hut and Collider to Nix, and the menu entries the CLI writes look for `neutron` in menu_path below (never
# a /nix/store path, which changes on every update).
{ lib, stdenvNoCC, fetchurl, buildFHSEnv, appimageTools, symlinkJoin, writeText
, sources ? lib.importJSON ./sources.json
}:

let
  fetch = name: p: fetchurl { inherit name; inherit (p) url hash; };

  collider = appimageTools.extract {
    pname = "neutron-collider-appimage";
    version = sources.collider.version;
    src = fetch "Collider-x86_64.AppImage" sources.collider;
  };

  marker = writeText "packaged.json" (builtins.toJSON (lib.recursiveUpdate
    (builtins.removeAttrs (lib.importJSON ../packaged.json) [ "_comment" ]) {
      channel = "nix-flake";
      package = "neutron-collider";
      update_command = "nix flake update neutron (then rebuild your system or home profile)";
      remove_command = "remove programs.neutron.enable (or the neutron package) from your configuration and rebuild";
      # Where a menu launch finds the `neutron` command on NixOS: the system profile, the per-user profile (NixOS
      # users.users.<name>.packages, home-manager), and `nix profile install`. Nothing is in /usr/bin there.
      menu_path = [ "/run/current-system/sw/bin" "/etc/profiles/per-user/$USER/bin"
                    "~/.nix-profile/bin" "~/.local/state/nix/profile/bin" ];
      versions = { mudhut = sources.mudhut.version; collider = sources.collider.version; };
    }));

  # The released files laid out like a package: bin/, share/neutron/packaged.json, share/icons.
  unwrapped = stdenvNoCC.mkDerivation {
    pname = "neutron-collider-unwrapped";
    version = sources.cli.version;
    dontUnpack = true;
    dontConfigure = true;
    dontBuild = true;
    installPhase = ''
      runHook preInstall
      install -Dm755 ${fetch "neutron" sources.cli} $out/bin/neutron
      install -Dm755 ${fetch "mudhut" sources.mudhut} $out/bin/mudhut
      cat > $out/bin/neutron-collider <<'SH'
      #!/bin/sh
      exec ${collider}/AppRun "$@"
      SH
      chmod 755 $out/bin/neutron-collider
      install -Dm644 ${marker} $out/share/neutron/packaged.json
      # The icon the CLI's menu entries name (Icon=neutron-collider) and Collider's own entry.
      for s in 32 128 512; do
        f=${collider}/usr/share/icons/hicolor/''${s}x''${s}/apps/collider.png
        [ -f "$f" ] && install -Dm644 "$f" $out/share/icons/hicolor/''${s}x''${s}/apps/neutron-collider.png
      done
      runHook postInstall
    '';
    # Our binaries run inside the FHS environment: never patch or strip them.
    dontFixup = true;
  };

  # nixpkgs' AppImage environment (what Collider's AppImage expects from the system: GTK, GL, fonts, ...), 64-bit only.
  appimageEnv = appimageTools.defaultFhsEnvArgs;

  fhs = name: buildFHSEnv {
    pname = name;
    version = sources.cli.version;
    runScript = name;
    multiArch = true;   # 32-bit libraries too: the runtime is a multilib Wine (its 32-bit side needs /lib/ld-linux.so.2)
    targetPkgs = pkgs: (appimageEnv.targetPkgs pkgs) ++ (appimageEnv.multiPkgs pkgs) ++ (with pkgs; [
      unwrapped
      python3            # the CLI is a Python program
      cabextract         # Microsoft's .cab files
      file               # the CLI reads executable types
      vulkan-tools       # vulkaninfo, for doctor
      pciutils           # GPU names
      xdg-utils desktop-file-utils shared-mime-info gtk3   # menu entries, file types, icon cache
      gst_all_1.gstreamer gst_all_1.gst-plugins-base gst_all_1.gst-plugins-good   # winegstreamer
      cups
    ]);
    # 64-bit AND 32-bit: what Wine links or loads by name. The 32-bit set covers the CLI's LIB32_LIBS (bin/neutron).
    multiPkgs = pkgs: with pkgs; [
      glibc zlib
      wayland libxkbcommon freetype fontconfig gnutls
      libx11 libxext libxcb libxrender libxrandr libxi libxcursor libxfixes libxcomposite libxinerama libxxf86vm
      vulkan-loader libglvnd libdrm
      alsa-lib libpulseaudio
      dbus udev
      krb5 openldap libunwind
      ocl-icd
    ];
    # The graphics drivers come from the system (/run/opengl-driver and /run/opengl-driver-32 on NixOS:
    # hardware.graphics.enable + enable32Bit, which the module turns on), as with Steam.
    profile = ''
      export NEUTRON_NIX=1
    '';
    meta.mainProgram = name;
  };
in
symlinkJoin {
  name = "neutron-collider-${sources.cli.version}";
  paths = [ (fhs "neutron") (fhs "mudhut") (fhs "neutron-collider") ];
  postBuild = ''
    mkdir -p $out/share/applications
    cp -r ${unwrapped}/share/icons $out/share/
    cat > $out/share/applications/neutron-collider.desktop <<'EOF'
    [Desktop Entry]
    Type=Application
    Name=Neutron Collider
    GenericName=Adobe Creative Cloud
    Comment=Install and run Adobe Creative Cloud apps on Linux
    Exec=neutron-collider
    Icon=neutron-collider
    Terminal=false
    StartupWMClass=collider
    Categories=Graphics;Photography;AudioVideo;
    EOF
  '';
  passthru = { inherit unwrapped sources; };
  meta = {
    description = "Neutron: run Adobe Creative Cloud apps on Linux (CLI, Mud Hut, Collider)";
    longDescription = ''
      Not affiliated with Adobe. Neutron downloads its Wine runtime and Microsoft's redistributables into your home
      folder when you run `neutron setup`; removing the package leaves them there (run `neutron uninstall` first).
    '';
    homepage = "https://neutronproject.org";
    license = with lib.licenses; [ lgpl21Only asl20 ];   # CLI LGPL-2.1; Mud Hut and Collider Apache-2.0
    sourceProvenance = [ lib.sourceTypes.binaryNativeCode ];
    platforms = [ "x86_64-linux" ];
    mainProgram = "neutron-collider";
  };
}
