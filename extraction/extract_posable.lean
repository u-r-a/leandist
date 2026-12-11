import Physlib
import QuantumInfo
open Lean

-- For each benchmark theorem, emit a POSABLE statement:
--   name \t universe-params(csv) \t pretty type (single line)
-- Posable form: `universe <params>` + `theorem probe : <type> := by sorry`.
set_option maxHeartbeats 0 in
run_cmd do
  let env ← getEnv
  let inputPath := (← IO.getEnv "PHYSLEAN_BENCH_INPUT").getD "physlean_bench.tsv"
  let outputPath := (← IO.getEnv "PHYSLEAN_POSABLE_OUTPUT").getD "physlean_posable.tsv"
  let txt ← IO.FS.readFile inputPath
  let lines := txt.splitOn "\n"
  let clean (s : String) : String := (s.replace "\n" " ").replace "\t" " "
  let mut out := ""
  let mut nOk := 0
  let mut nFail := 0
  for l in lines do
    let nmStr := ((l.splitOn "\t").headD "")
    if nmStr.isEmpty then continue
    let nm := nmStr.toName
    match env.find? nm with
    | some ci =>
      try
        let fmt ← Elab.Command.liftTermElabM <|
          withOptions (fun o => ((o.set `pp.fullNames true).set `pp.deepTerms true).set `pp.maxSteps 100000) <|
            Meta.ppExpr ci.type
        let sig := clean (fmt.pretty 100000)
        let ups := String.intercalate "," (ci.levelParams.map toString)
        out := out ++ s!"{nmStr}\t{ups}\t{sig}\n"
        nOk := nOk + 1
      catch _ =>
        nFail := nFail + 1
    | none => nFail := nFail + 1
  IO.FS.writeFile outputPath out
  IO.println s!"DONE posable={nOk} fail={nFail}"
