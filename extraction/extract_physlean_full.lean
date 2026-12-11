import Physlib
import QuantumInfo

open Lean

/-!
Reproduce the retrieval corpus and theorem-premise benchmark, and additionally
emit an all-project-declaration dependency graph for provenance auditing.

Run inside the pinned PhysLib checkout:

  PHYSLEAN_OUTPUT_DIR=/path/to/artifact/benchmark lake env lean extract_physlean_full.lean

Outputs:
* `physlean_corpus.tsv`: visible project declarations and signatures.
* `physlean_bench.tsv`: theorems with at least one direct visible theorem
  dependency in their stored proof value (the original benchmark labels).
* `physlean_graph.tsv`: all project declarations, including internal/generated
  nodes. The type and stored-value columns record expression references.
  The all_deps column also includes structural references reported by Lean.
-/

private def clean (s : String) : String :=
  (s.replace "\n" " ").replace "\t" " "

private def kindString : ConstantInfo → String
  | .defnInfo _   => "def"
  | .thmInfo _    => "thm"
  | .opaqueInfo _ => "other"
  | .axiomInfo _  => "other"
  | .quotInfo _   => "other"
  | .inductInfo _ => "other"
  | .ctorInfo _   => "other"
  | .recInfo _    => "other"

private def moduleName (env : Environment) (declName : Name) : String :=
  match env.getModuleIdxFor? declName with
  | some idx => toString env.header.moduleNames[idx.toNat]!
  | none => ""

private def isProjectModule (module : String) : Bool :=
  module == "Physlib" || module.startsWith "Physlib." ||
  module == "QuantumInfo" || module.startsWith "QuantumInfo."

private def sortedNames (names : NameSet) : List Name :=
  names.toArray.toList.mergeSort Name.lt

private def csvNames (names : List Name) : String :=
  String.intercalate "," (names.map toString)

private def projectDeps
    (projectNames : NameSet) (self : Name) (names : NameSet) : List Name :=
  sortedNames <| (names.filter fun name => name != self && projectNames.contains name)

set_option maxHeartbeats 0 in
run_cmd do
  let env ← getEnv
  let outputDir := (← IO.getEnv "PHYSLEAN_OUTPUT_DIR").getD "."
  let constants := env.constants.toList.filter fun (name, _) =>
    isProjectModule (moduleName env name)
  let constants := constants.mergeSort fun a b => Name.lt a.1 b.1

  let mut projectNames : NameSet := {}
  for (name, _) in constants do
    projectNames := projectNames.insert name

  let mut corpusLines : Array String := #[]
  let mut benchmarkLines : Array String := #[]
  let mut graphLines : Array String :=
    #["name\tkind\tmodule\tinternal\ttype_deps\tvalue_deps\tall_deps"]
  let mut corpusCount := 0
  let mut theoremCount := 0
  let mut graphCount := 0

  for (name, ci) in constants do
    let module := moduleName env name
    let internal := name.isInternalDetail
    let typeDeps := projectDeps projectNames name ci.type.getUsedConstantsAsSet
    let valueSet := match ci.value? true with
      | some value => value.getUsedConstantsAsSet
      | none => {}
    let valueDeps := projectDeps projectNames name valueSet
    let allDeps := projectDeps projectNames name ci.getUsedConstantsAsSet
    graphLines := graphLines.push
      s!"{name}\t{kindString ci}\t{module}\t{if internal then 1 else 0}\t{csvNames typeDeps}\t{csvNames valueDeps}\t{csvNames allDeps}"
    graphCount := graphCount + 1

    if internal then
      continue

    try
      let fmt ← Elab.Command.liftTermElabM <|
        withOptions
          (fun opts =>
            (((opts.set `pp.fullNames true).set `pp.deepTerms true).set `pp.maxSteps 100000).set
              `maxRecDepth 100000)
          (Meta.ppExpr ci.type)
      let signature := clean (fmt.pretty 100000)
      corpusLines := corpusLines.push s!"{name}\t{kindString ci}\t{module}\t{signature}"
      corpusCount := corpusCount + 1

      match ci with
      | .thmInfo theoremInfo =>
        let directTheorems := projectDeps projectNames name theoremInfo.value.getUsedConstantsAsSet |>.filter fun dep =>
          !dep.isInternalDetail && (env.find? dep).any ConstantInfo.isTheorem
        if !directTheorems.isEmpty then
          benchmarkLines := benchmarkLines.push
            s!"{name}\t{module}\t{csvNames directTheorems}\t{signature}"
          theoremCount := theoremCount + 1
      | _ => pure ()
    catch _ =>
      pure ()

  IO.FS.createDirAll outputDir
  IO.FS.writeFile (outputDir ++ "/physlean_corpus.tsv")
    (String.intercalate "\n" corpusLines.toList ++ "\n")
  IO.FS.writeFile (outputDir ++ "/physlean_bench.tsv")
    (String.intercalate "\n" benchmarkLines.toList ++ "\n")
  IO.FS.writeFile (outputDir ++ "/physlean_graph.tsv")
    (String.intercalate "\n" graphLines.toList ++ "\n")
  IO.println s!"DONE corpus={corpusCount} benchmark={theoremCount} graph={graphCount}"
