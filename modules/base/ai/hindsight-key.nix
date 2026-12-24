{config, ...}: let
  inherit (config) username ompProfiles;
in {
  # The key omp sends to Hindsight (hosts/server/hindsight.nix) with every request. omp reads it as
  # HINDSIGHT_API_TOKEN from the .env in its agent dir; config.yml would put it in the Nix store.
  flake.modules.nixos.base = {config, ...}: {
    sops.secrets.hindsight-api-key = {};
    sops.templates."hindsight-omp.env" = {
      owner = username;
      content = "HINDSIGHT_API_TOKEN=${config.sops.placeholder.hindsight-api-key}\n";
    };
  };

  flake.modules.homeManager.base = {
    config,
    osConfig,
    ...
  }: let
    env = config.lib.file.mkOutOfStoreSymlink osConfig.sops.templates."hindsight-omp.env".path;
  in {
    home.file = ompProfiles.inEach {".env".source = env;};
  };
}
