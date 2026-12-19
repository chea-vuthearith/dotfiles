{
  # Local LLM for Hindsight (hindsight.nix) on the GTX 1050 Ti (nvidia.nix).
  # Loopback only; Hindsight reaches it via host networking.
  flake.modules.nixos.host-server = {pkgs, ...}: {
    services.ollama = {
      enable = true;
      # = ollama-cuda, but against cudaPackages_12: CUDA 13 dropped sm_61 (nvidia.nix).
      # Overriding ollama-cuda itself would still evaluate its CUDA 13 build and fail.
      package = pkgs.ollama.override {
        acceleration = "cuda";
        cudaPackages = pkgs.cudaPackages_12;
      };
      host = "127.0.0.1";
      # Q4, ~2-2.5 GB each: one fits the 4 GB VRAM with an 8k context; Ollama swaps them.
      # qwen2.5:3b for Hindsight, qwen3:4b for commitments (better precision, see commitments.nix).
      loadModels = ["qwen2.5:3b" "qwen3:4b"];
    };
    # Ollama probes GPUs once at startup; at boot it raced the nvidia module load and
    # settled on CPU. nvidia-persistenced is up only once the driver is initialised.
    systemd.services.ollama = {
      after = ["nvidia-persistenced.service"];
      wants = ["nvidia-persistenced.service"];
      # Model loads and CPU fallback must not starve Frigate's CPU detector (frigate.nix).
      serviceConfig = {
        Nice = 10;
        CPUWeight = 20;
      };
    };
  };
}
