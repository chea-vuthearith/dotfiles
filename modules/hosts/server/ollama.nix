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
      # One model for every consumer (Hindsight, commitments, omp check judge): Q4 ~3.3 GB fits
      # the 4 GB VRAM alone; two models evicted each other on every call.
      loadModels = ["qwen3.5:4b"];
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
        # The runner normally holds ~1.6 GB anonymous memory plus ~0.8 GB of mapped weights for its CPU layers
        # (the unit measured 2.1–3.3 GB with page cache), but it has grown to 6+ GB with 4.9 GB in swap. At that
        # size earlyoom killed it server-wide (76 earlyoom entries name llama-server in 14 days), taking other
        # processes along. These caps make the kernel kill only the runner inside this unit; Ollama starts a
        # fresh one on the next request (6–22 s).
        MemoryHigh = "3584M";
        MemoryMax = "4G";
        MemorySwapMax = "1G";
      };
    };
  };
}
