{
  # Hindsight long-term memory server for omp (memory.backend: hindsight in base/ai).
  # API :8888, web UI :9999; host networking keeps both behind the NixOS firewall,
  # so they are reachable only over tailscale0 (trusted in base/tailscale.nix).
  flake.modules.nixos.host-server = {
    config,
    lib,
    ...
  }: let
    # sops `hindsight-env`: HINDSIGHT_API_LLM_API_KEY=sk-ant-oat01-... (an Anthropic OAuth token),
    # unused with the ollama provider; kept for switching back to the Anthropic provider.
    envFile = config.sops.secrets.hindsight-env.path;
    keyEnv = config.sops.templates."hindsight-server.env";
  in {
    sops.secrets.hindsight-env = {};
    # The key is the login of the web page, and what the page and omp (base/ai/hindsight-key.nix) send to the API.
    # To read it: sudo cat /run/secrets/hindsight-api-key
    sops.templates."hindsight-server.env" = {
      content = ''
        HINDSIGHT_API_TENANT_API_KEY=${config.sops.placeholder.hindsight-api-key}
        HINDSIGHT_CP_ACCESS_KEY=${config.sops.placeholder.hindsight-api-key}
        HINDSIGHT_CP_DATAPLANE_API_KEY=${config.sops.placeholder.hindsight-api-key}
      '';
      restartUnits = ["docker-hindsight.service"];
    };
    virtualisation.oci-containers = {
      backend = "docker";
      containers.hindsight = {
        image = "ghcr.io/vectorize-io/hindsight:1.0.0";
        # Embedded Postgres (pg0) lives in this named volume.
        volumes = ["hindsight-data:/home/hindsight/.pg0"];
        environment = {
          # Refuse API and MCP requests without the key; only /health, /version, /metrics and /docs stay open.
          HINDSIGHT_API_TENANT_EXTENSION = "hindsight_api.extensions.builtin.tenant:ApiKeyTenantExtension";
          # Local Ollama (ollama.nix); runs one request at a time on the 4 GB GPU.
          HINDSIGHT_API_LLM_PROVIDER = "ollama";
          # Chosen by test on real saves; how it compares and what else fits the GPU is in ollama.nix.
          HINDSIGHT_API_LLM_MODEL = "gemma4:e2b-it-q4_K_M";
          HINDSIGHT_API_LLM_BASE_URL = "http://127.0.0.1:11434";
          # Only sent on Ollama's native API; tool calls (mental-model refreshes, reflect) use the OpenAI one and
          # get the server default, so ollama.nix sets the same number. A mismatch reloads the model on every switch.
          HINDSIGHT_API_LLM_OLLAMA_NUM_CTX = "8192";
          # Reflect assumes 100k and Ollama silently cuts the prompt; split at 6k to leave room for tools and the answer.
          HINDSIGHT_API_REFLECT_MAX_CONTEXT_TOKENS = "6000";
          # Small models sometimes repeat themselves without end. Uncapped, such a chunk ran into the 2 min timeout four
          # times per try and held every other save up. At the cap Hindsight splits the chunk and extracts each half.
          # Healthy extractions stay under 2000 tokens. RETAIN_MAX_COMPLETION_TOKENS can't go below the chunk size (3000).
          HINDSIGHT_API_RETAIN_LLM_EXTRA_BODY = builtins.toJSON {options.num_predict = 2048;};
          HINDSIGHT_API_LLM_MAX_CONCURRENT = "1";
          # Two tasks, one slot reserved for retain: a queue of mental-model refreshes can never block saves, and
          # saves can't block refreshes for good. Not more: all tasks share one Ollama request at a time, and with
          # 8 each task's 3600 s wall clock (RETAIN_WALL_TIMEOUT) expired while waiting on the others.
          HINDSIGHT_API_WORKER_MAX_SLOTS = "2";
          HINDSIGHT_API_WORKER_RETAIN_RESERVED_SLOTS = "1";
          HINDSIGHT_API_WORKER_CONSOLIDATION_RESERVED_SLOTS = "0";
          # Observation consolidation adds LLM calls per retain; too slow locally.
          HINDSIGHT_API_ENABLE_OBSERVATIONS = "false";
          # Stable identity so tasks claimed before a restart are resumed.
          HINDSIGHT_API_WORKER_ID = "hindsight";
        };
        environmentFiles = [envFile keyEnv.path];
        # On a stop the worker waits up to 30 s for its tasks, then puts them back in the queue. Docker kills after
        # 10 s and the image's start script after 30 s, which systemd reports as a failure; give both longer.
        extraOptions = ["--network=host" "--shm-size=1g" "--stop-timeout=60"];
        cmd = ["bash" "-c" ''exec bash <(sed "s/local timeout=30$/local timeout=50/" /app/start-all.sh)''];
      };
    };

    systemd.services.docker-hindsight = {
      # Skip (instead of crash-looping) until the host can decrypt the token.
      unitConfig = {
        ConditionPathExists = envFile;
        # Never give up restarting.
        StartLimitIntervalSec = lib.mkForce 0;
      };
      # earlyoom SIGTERMs hindsight-api under memory pressure; the container then
      # exits 0, which on-failure (the oci-containers default) does not restart.
      serviceConfig = {
        Restart = lib.mkForce "always";
        RestartSec = "10s";
      };
    };
  };
}
