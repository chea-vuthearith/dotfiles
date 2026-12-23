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
      # Hindsight is the only consumer (commitments uses Claude Haiku; the away-mode check judge uses a heuristic).
      # qwen2.5:3b (Q4, ~1.9 GB) loads all 37 layers onto the 4 GB card. qwen3.5:4b loaded only 23 of 33 plus a
      # vision projector: calls took 1-2 min, Hindsight timed out on about half of them and the runner leaked memory.
      loadModels = ["qwen2.5:3b"];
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
        # Safety cap. qwen3.5:4b's partly CPU-run runner grew to 6+ GB with 4.9 GB in swap, until earlyoom killed
        # it server-wide and took other processes along (76 earlyoom entries name llama-server in 14 days). With
        # these caps the kernel kills only the runner inside this unit; Ollama starts a fresh one on the next request.
        MemoryHigh = "3584M";
        MemoryMax = "4G";
        MemorySwapMax = "1G";
      };
    };
  };
}
