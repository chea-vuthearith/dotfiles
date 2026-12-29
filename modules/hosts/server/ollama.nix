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
      # The model must load 100% on the 4 GB card with 8k context, or calls run into Hindsight's 2 min timeout:
      # qwen3.5:4b, qwen3:4b, ministral-3:3b and phi4-mini don't. gemma4:e2b does (1.6 GB of VRAM; its per-layer
      # embeddings stay in RAM). On 7 real saves it kept 131 of 174 key points; qwen2.5:3b kept 34.
      loadModels = ["gemma4:e2b-it-q4_K_M"];
      environmentVariables = {
        # Same as HINDSIGHT_API_LLM_OLLAMA_NUM_CTX (hindsight.nix), for requests that can't carry a context size.
        OLLAMA_CONTEXT_LENGTH = "8192";
        # MiB. llama-server keeps old prompts in RAM, up to 8 GiB by default; that was the steady memory growth.
        LLAMA_ARG_CACHE_RAM = "512";
      };
    };
    # Ollama probes GPUs once at startup; at boot it raced the nvidia module load and
    # settled on CPU. nvidia-persistenced is up only once the driver is initialised.
    systemd.services.ollama = {
      after = ["nvidia-persistenced.service"];
      wants = ["nvidia-persistenced.service"];
      unitConfig.StartLimitIntervalSec = 0;
      # Model loads and CPU fallback must not starve Frigate's CPU detector (frigate.nix).
      serviceConfig = {
        Nice = 10;
        CPUWeight = 20;
        # Safety cap. With the default prompt cache the runner grew to 6+ GB, 4.9 GB of it in swap, until earlyoom killed
        # it server-wide and took other processes along (76 earlyoom entries name llama-server in 14 days). With
        # these caps the kernel kills only the runner inside this unit; Ollama starts a fresh one on the next request.
        # systemd's default OOMPolicy (stop) would take the whole unit down after such a kill, and upstream sets no Restart.
        OOMPolicy = "continue";
        # Not on-failure: earlyoom's SIGTERM is a clean exit.
        Restart = "always";
        RestartSec = "5s";
        MemoryHigh = "3584M";
        MemoryMax = "4G";
        MemorySwapMax = "1G";
      };
    };
  };
}
