{
  # The Pi's firmware loads kernel and initrd itself from the FAT partition, as on Debian's Pi
  # images. No U-Boot: it would need its own USB driver to work with the disk's USB bridge.
  # Mainline kernel: it is in the binary cache, the vendor kernel would be compiled.
  flake.modules.nixos.host-pi = {
    config,
    lib,
    pkgs,
    ...
  }: let
    firmware = "${pkgs.raspberrypifw}/share/raspberrypi/boot";
    # Every kernel gets a directory; `os_prefix` in config.txt picks one. The previous one stays:
    # to go back without a shell, put its name (previous.txt) into config.txt on another computer.
    install = pkgs.writeShellScript "install-pi-boot" ''
      set -euo pipefail
      export PATH=${lib.makeBinPath [pkgs.coreutils pkgs.gnused pkgs.util-linux]}
      system=$(readlink -f "$1")
      boot=/boot
      # Opening it triggers the automount.
      [[ $(stat -f -c %T $boot/.) == msdos ]] || { echo "$boot is not mounted; the next boot would use the old system" >&2; exit 1; }

      name=$(basename "$system" | cut -c1-12)
      current=$(sed -n 's|^os_prefix=\(.*\)/$|\1|p' $boot/config.txt 2>/dev/null || true)

      # Room for the new one first: only the running choice has to survive.
      for dir in $boot/os/*/; do
        dir=os/$(basename "$dir")
        [[ $dir == "$current" || $dir == "os/$name" ]] || rm -rf "''${boot:?}/$dir"
      done

      mkdir -p $boot/os/$name
      cp "$system/kernel" $boot/os/$name/kernel.img
      cp "$system/initrd" $boot/os/$name/initrd.img
      cp "$system/dtbs/broadcom/bcm2711-rpi-4-b.dtb" $boot/os/$name/
      echo "init=$system/init $(cat "$system/kernel-params")" > $boot/os/$name/cmdline.txt
      cp ${firmware}/start4.elf ${firmware}/fixup4.dat $boot/
      sync -f $boot

      # Last, and in one step: from here on the new system boots.
      {
        echo "arm_64bit=1"
        echo "upstream_kernel=1"
        echo "enable_uart=1"
        echo "os_prefix=os/$name/"
        echo "kernel=kernel.img"
        echo "initramfs initrd.img followkernel"
      } > $boot/config.new
      sync -f $boot
      mv $boot/config.new $boot/config.txt
      [[ -z $current || $current == "os/$name" ]] || echo "$current/" > $boot/previous.txt
      sync -f $boot
    '';
  in {
    hardware.deviceTree = {
      enable = true;
      filter = "bcm2711-rpi-4-b.dtb";
    };
    boot = {
      loader.external = {
        enable = true;
        installHook = install;
      };
      # The SSD's USB bridge (Initio 13fd:5912) without UAS: such bridges are known to drop out
      # under UAS on the Pi 4. Slower, which does not matter here: video goes to the server.
      kernelParams = ["console=tty0" "usb-storage.quirks=13fd:5912:u"];
    };
    # Unfree firmware blob; `core` allows unfree.
    environment.etc."pi-firmware-version".text = pkgs.raspberrypifw.version;
  };
}
