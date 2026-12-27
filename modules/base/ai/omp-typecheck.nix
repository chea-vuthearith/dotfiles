{
  # Checks the types of our omp extensions and tools (./omp) against the omp we install:
  #   nix build --no-link .#nixosConfigurations.server.pkgs.omp-agent-src
  # The output is the checked ./omp. ./default.nix deploys from it, so a host with a type error does not build.
  flake.modules.nixos.base.nixpkgs.overlays = [
    (final: _prev: {
      # omp ships only its TypeScript sources, and checking those with ours takes 2.4 GB. These are their
      # declarations, built once per omp version; checking against them takes 250 MB and a second.
      omp-types = final.callPackage ({
        omp,
        runCommand,
        typescript,
        writers,
      }: let
        root = "${omp}/lib/omp";
        tsconfig = writers.writeJSON "tsconfig.json" {
          extends = "${omp.src}/tsconfig.base.json";
          compilerOptions = {
            typeRoots = ["${omp.src}/types" "${root}/node_modules/@types"];
            noEmit = false;
            noCheck = true;
            declaration = true;
            emitDeclarationOnly = true;
            rootDir = "${root}/packages";
          };
          include = ["${root}/packages/*/src"];
        };
      in
        runCommand "omp-types-${omp.version}" {nativeBuildInputs = [typescript];} ''
          tsc -p ${tsconfig} --outDir $out/packages
          for package in ${root}/packages/*/package.json; do
            dir=$out/packages/$(basename "$(dirname "$package")")
            if [ -d "$dir" ]; then
              sed -E '/"types":/s#(src/.*)\.tsx?"#\1.d.ts"#' "$package" > "$dir/package.json"
            else
              ln -s "$(dirname "$package")" "$dir" # hand-written declarations only
            fi
          done
          mkdir $out/node_modules
          ln -s ${root}/node_modules/* $out/node_modules/
          rm $out/node_modules/@oh-my-pi
          cp -r --no-preserve=mode ${root}/node_modules/@oh-my-pi $out/node_modules/ # relative links into packages/
        '') {};

      omp-agent-src = final.callPackage ({
        bun,
        omp,
        omp-types,
        runCommand,
        typescript,
        writers,
      }: let
        tsconfig = writers.writeJSON "tsconfig.json" {
          extends = "${omp.src}/tsconfig.base.json";
          compilerOptions = {
            typeRoots = ["${omp.src}/types" "${omp-types}/node_modules/@types"];
            allowImportingTsExtensions = true;
          };
          include = ["./**/*.ts"];
        };
      in
        runCommand "omp-agent-src" {nativeBuildInputs = [bun typescript];} ''
          cp -r --no-preserve=mode ${./omp} src
          cp ${tsconfig} src/tsconfig.json
          ln -s ${omp-types}/node_modules src/node_modules
          if grep -rl --include=*.ts @ts-nocheck ${./omp}; then
            echo "remove @ts-nocheck: a file that opts out is not checked" >&2
            exit 1
          fi
          tsc -p src --pretty false
          bun src/lib/card-badges.test.ts
          cp -r ${./omp} $out
        '') {};
    })
  ];
}
