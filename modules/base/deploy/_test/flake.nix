# The flake the test VM deploys, standing in for this repo.
{
  inputs = {
    nixpkgs.url = "path:@nixpkgs@";
    secrets = {
      url = "git+ssh://git@github.com/test/secrets.git";
      flake = false;
    };
  };
  outputs = {
    self,
    nixpkgs,
    secrets,
  }: {
    nixosConfigurations.machine = nixpkgs.lib.nixosSystem {
      specialArgs = {inherit self;};
      modules = [
        "${nixpkgs}/nixos/modules/testing/test-instrumentation.nix"
        "${nixpkgs}/nixos/modules/virtualisation/qemu-vm.nix"
        ./configuration.nix
        ./change.nix
        {
          nixpkgs.hostPlatform = "x86_64-linux";
          environment.etc."from-secrets".source = "${secrets}/value";
        }
      ];
    };
  };
}
