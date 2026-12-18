"""Prepare the SEVEN steady-state PSS/E cases and save them in one folder.   (CTUIL, written 2026-10-13)

WHY
    The 34 dynamic simulation scenarios only need seven distinct operating points. This file builds
    those seven dispatched .sav files ONCE, independently of the MTB pipeline (no setup / case objects),
    and saves them in a folder. The dynamic scenarios then pick the file they need.

THE SEVEN CASES (SEVEN_CASES below; P % of cq_mw at the PoI, V at the PoI, power factor at the PoI)
        C1  100 % P   1.00 pu   upf
        C2   50 % P   1.00 pu   upf
        C3   25 % P   1.00 pu   upf
        C4   10 % P   1.00 pu   upf
        C5   90 % P   1.00 pu   upf
        C6  100 % P   0.95 pu   0.95 lag
        C7  100 % P   1.05 pu   0.95 lead

HOW ONE CASE IS SOLVED  (same logic as set_dispatch.py / dispatch_adapter.py, nothing new invented)
    Voltage is set from the GRID side: the Thevenin source voltage E, i.e. the scheduled voltage of the
    slack (swing) generator at grid_bus. The slack generator ALWAYS regulates its OWN bus (IREG = 0) --
    there is NO remote regulation of the PoI bus anywhere in this file.

    Outer loop (one "pass" per source voltage E, at most V_MAX_PASSES):
      1. load the flat BASE case (never modified, so Q limits are never already frozen)
      2. write E at the grid bus, own-bus regulation, save as a work file
      3. set_dispatch.run_case on the work file   -> P first, then Q (its own P/Q rounds), file saved
         (CTUIL MODIFICATION 2026-10-14) Q not zero (0.95 lead / lag): E is NOT kept fixed during this step.
         E = V - (P R + Q X)/V + delta with P, Q at the POI: the target values during the P stage, and during
         the Q stage the commanded machine P, Q less the network losses (re-written before EVERY load flow),
         so the PoI voltage stays near the target while Q is walked to e.g. -33 % of P (0.95 lead) and the
         load flow converges. Unity PF cases (Q = 0) keep one fixed E.
      4. read V at the PoI bus AFTER P and Q are final
      5. re-solve the final state and CHECK ALL THREE against their thresholds:
              |P - P_target| <= P tolerance,  |Q - Q_target| <= Q tolerance,  |V - V_target| <= V tolerance
         all three satisfied  -> case accepted, file kept
         otherwise            -> E (tracked mode: the offset delta) += step x (V_target - V_poi), go back
                                 to 1 (so P, Q and V are all
                                 set again after V moved them), the step halves whenever the error
                                 changes sign (damping, stops the flip-flop seen at 0.95 / 1.05 pu)
    A case is NEVER accepted on P and Q alone: V is checked after P and Q are final, in the same solved
    state, and P and Q are measured again in that state.

OUTPUT  (in output_dir)
        <tag>_V<v>_<P>pct_PF<pf><lag|lead>.sav          the dispatched case (accepted cases only)
        <same name>_report.csv                           per-machine P and Q report (from set_dispatch)
        <same name>.json                                 E_thevenin, P, Q, V achieved, passes (sidecar)
        seven_cases_summary.csv                          one row per case, including failed ones
        _work\\<tag>_V<v>\\                               work files; non-convergence / INFEASIBLE debug
                                                         cases are left here for inspection
    NOT-ACCEPTED CASES (CTUIL MODIFICATION 2026-10-14): one failed case never stops the others. It is saved
    under its status so you can see exactly which case to improve:
        <name>_NOT_ACHIEVABLE.sav / .json   operating point cannot be reached (infeasible at the required
                                            voltage, P/Q missed while V is right, source voltage out of range);
                                            the .sav is the last SOLVED state (e.g. the extreme-limit case)
        <name>_NOT_CONVERGED.sav / .json    load flow did not converge, or V search ran out of passes; the
                                            .sav is the input of the failing pass (flat case + that source
                                            voltage), set_dispatch diagnostics stay in _work
        (unexpected error)                  no .sav, only the log line and the summary row
    The .json gives the reason and the last P, Q, V, E against their targets; seven_cases_summary.csv has
    one row per case with status and reason. A normal <name>.sav exists ONLY for an accepted case, so a
    stale or unconverged file can never be mistaken for a valid one.

CALLING
        from prepare_seven_cases import prepare_seven_cases
        results = prepare_seven_cases(sav_in=r"C:\\...\\base_flat.sav", poi_bus=100, poi_meas_bus=40003,
                                      grid_bus=1, cq_mw=1000, output_dir=r"C:\\...\\seven_cases")
        or edit USER_SETTINGS at the bottom and run this file.

WHO CALLS WHOM
  prepare_seven_cases
   |-- _check_base_case
   `-- _run_one_case
        |-- _read_grid_rx               (R, X of the Thevenin branch; Q not zero cases only)
        |-- _ESource / _e_follows_dispatch   (E re-written before every load flow when Q is not zero)
        |-- _set_grid_source
        |-- sd.run_case                 (P then Q; from set_dispatch.py, unchanged)
        |-- sd.solve_and_measure        (final P, Q re-read)
        |-- _read_voltage
        `-- _write_sidecar

STAGE ONE (CTUIL MODIFICATION 2026-10-14): ROBUSTNESS LADDER, BEST STATE, BEST_EFFORT
    Every pass of the V loop tries the steps of LADDER in order until a load flow set is solved:
        1. warm start  - start from the previous pass's SOLVED state (real Qmax / Qmin put back, Q kept as starting
                         values), only E changes, so the work of the last pass is not thrown away
        2. cold start  - the method used before: flat base case + E, P then Q from scratch (LAST fallback)
    More steps are added later by writing one function and one line in LADDER (see the list there).
    After EVERY converged load flow P, Q, V are scored against their tolerances and the best SOLVED state seen
    is kept. A case that cannot be accepted is saved under its status, never silently dropped:
        OK             all of P, Q, V within tolerance                       <name>.sav
        BEST_EFFORT    attempts used up, best SOLVED state saved             <name>_BEST_EFFORT.sav / .json
        NOT_ACHIEVABLE proven unreachable (real maximum reported)            <name>_NOT_ACHIEVABLE.sav / .json
        NOT_CONVERGED  no solved state at all                                <name>_NOT_CONVERGED.sav / .json
    The .json lists every attempt (pass, step, E, outcome). Settings: use_warm_start, attempt_budget, save_best_effort.
    CAPACITY-LIMITED MODE (set_dispatch.py, S0b): a target a little above the installed Pmax is accepted when with
    every inverter at Pmax and Q set for the PF the PoI P is still within the P tolerance (capacity_limited setting).

FILES TOUCHED: set_dispatch.py has ONE dated addition (CAPACITY_LIMITED_MODE switch + the S0b block in set_p, old
code untouched). dispatch_adapter.py is not used or changed.
PSS/E API calls NOT yet verified on a live session (flagged where used): psspy.brndt2 option string
('RXPU'), psspy.busint('TYPE'). Both are wrapped so a failure only skips the estimate / the warning.
"""
import contextlib
import csv
import json
import math
import os
import shutil
from datetime import datetime

try:                                          # same import style as dispatch_adapter.py, plus plain use
    import set_dispatch as sd
except ModuleNotFoundError as _exc:           # CTUIL 2026-10-14: only "set_dispatch not found" falls back; a real error
    if getattr(_exc, "name", None) != "set_dispatch":   # inside it (e.g. psspy import) is shown as it is
        raise
    from PSSE_code import set_dispatch as sd

psspy = sd.psspy
_i, _f = sd._i, sd._f

# ------------------------------------------------------------------------------ settings
V_TOLERANCE_DEFAULT = 0.002     # pu, accepted error of the PoI voltage (same default as dispatch_adapter.py)
ATTEMPT_BUDGET_DEFAULT = 60       # CTUIL 2026-10-14: max ladder attempts per case (all passes together)
V_MAX_PASSES = 25               # max source-voltage passes per case (same as dispatch_adapter.py, was 6)
E_MIN, E_MAX = 0.80, 1.20       # pu, the source voltage is never allowed outside this range
SUMMARY_CSV = "seven_cases_summary.csv"
UPF_PF = 0.9999                 # pf at or above this = unity power factor: Q = 0, E needs no estimate

# The seven cases. tag -> file name prefix. pf = 1.0 is unity power factor (pf_type is then irrelevant).
SEVEN_CASES = [
    dict(tag="C1", p_pct=100.0, v_poi=1.00, pf=1.00, pf_type="lag"),
    dict(tag="C2", p_pct=50.0,  v_poi=1.00, pf=1.00, pf_type="lag"),
    dict(tag="C3", p_pct=25.0,  v_poi=1.00, pf=1.00, pf_type="lag"),
    dict(tag="C4", p_pct=10.0,  v_poi=1.00, pf=1.00, pf_type="lag"),
    dict(tag="C5", p_pct=90.0,  v_poi=1.00, pf=1.00, pf_type="lag"),
    dict(tag="C6", p_pct=100.0, v_poi=0.95, pf=0.95, pf_type="lag"),
    dict(tag="C7", p_pct=100.0, v_poi=1.05, pf=0.95, pf_type="lead"),
]


class CaseFailed(Exception):
    """One case could not be prepared (message says why). The other cases still run.

    CTUIL MODIFICATION 2026-10-14: carries a status so the failure is saved under a clear name.
        NOT_ACHIEVABLE - the operating point itself cannot be reached (extreme-limit state at the right
                         voltage, P/Q target missed while V is right, source voltage out of range)
        NOT_CONVERGED  - a load flow did not converge, or the V search ran out of passes
        ERROR          - anything unexpected (no file of the case is saved, only the log / summary)
    """
    def __init__(self, message, status="NOT_ACHIEVABLE"):
        super().__init__(message)
        self.status = status


STATUS_SUFFIXES = ("NOT_ACHIEVABLE", "NOT_CONVERGED", "BEST_EFFORT")   # CTUIL 2026-10-14: BEST_EFFORT added


# ------------------------------------------------------------------------------ small PSS/E helpers
def _set_grid_source(grid_bus, e_pu, grid_source_fn=None):
    """Write the Thevenin source voltage E at the grid bus; the slack generator regulates its OWN bus.

    Takes    : grid_bus - bus of the slack / grid generator; e_pu - scheduled voltage in pu.
               grid_source_fn - optional hook f(psspy, e_pu), e.g. a wrapper around the MTB
                                apply_grid_source, if the grid model must be written some other way.
    Gives    : nothing; raises CaseFailed if PSS/E refuses.
    How      : psspy.plant_data(grid_bus, [0], [E, _f]) -- the same call dispatch_adapter.py uses in
               apply_grid_source and in its roll-back. IREG = 0 means own-bus regulation, so any remote
               regulation left in the base file is switched off here as well.
    """
    if grid_source_fn is not None:
        grid_source_fn(psspy, e_pu)
        return
    ierr = psspy.plant_data(grid_bus, [0], [e_pu, _f])
    if ierr:
        raise CaseFailed(f"could not write the source voltage at bus {grid_bus} (plant_data ierr={ierr})")


def _read_voltage(bus):
    """Solved voltage magnitude (pu) of a bus, same call as read_poi_voltage in dispatch_adapter.py."""
    ierr, v = psspy.busdat(bus, "PU")
    if ierr != 0 or v is None:
        raise RuntimeError(f"could not read the voltage of bus {bus}, ierr={ierr}")
    return v


def _read_grid_rx(grid_bus, grid_to_bus, grid_ckt, grid_rx_pu=None):
    """R and X of the Thevenin grid branch, pu on the system MVA base. (CTUIL MODIFICATION 2026-10-14)

    Takes    : grid_bus, grid_to_bus, grid_ckt - the branch (read with psspy.brndt2); or grid_rx_pu =
               (R, X) given directly, which is used instead and needs no PSS/E call.
    Gives    : (R, X, sbase) or None if neither is available / readable (a warning says why).
    PRECAUTION: the brndt2 option string ('RXPU', else 'RX') is not verified on a live PSS/E here. If it
    fails, pass grid_rx_pu=(R, X) instead.
    """
    try:
        sbase = psspy.sysmva()
        if grid_rx_pu is not None:
            return float(grid_rx_pu[0]), float(grid_rx_pu[1]), sbase
        if grid_to_bus is None:
            return None
        z = None
        for key in ("RXPU", "RX"):
            ierr, z = psspy.brndt2(grid_bus, grid_to_bus, str(grid_ckt), key)
            if ierr == 0:
                break
        else:
            raise RuntimeError(f"brndt2 ierr={ierr}")
        return z.real, z.imag, sbase
    except Exception as exc:
        print(f"[WARNING] -- could not read the grid branch impedance ({exc}).")
        return None


class _ESource:
    """The Thevenin source voltage E of one case, in one of two modes. (CTUIL MODIFICATION 2026-10-14)

    PLAIN   (unity power factor, Q = 0, or R/X unavailable): E is one fixed value per pass, as before.
            Starts at V_POI; the pass loop corrects it from the solved PoI voltage.
    TRACKED (Q not zero, i.e. 0.95 lead / lag): E = V_POI - (P R + Q X) / V_POI + delta, with P, Q at the
            POINT OF INTERCONNECTION and R, X the grid branch (pu on system MVA). delta (starts at 0) is the
            only thing the pass loop corrects. Which P, Q is used depends on the stage run_case is in:
              P stage  (machine Q limits not yet frozen): the TARGET PoI P and Q, E fixed. The plant Q is
                       whatever the base case had and is not meaningful here.
              Q stage  (set_q has frozen every machine, Qmax = Qmin): the commanded machine totals, converted
                       to PoI values with the network losses measured at the previous load flow
                           P_poi = sum P_machines - p_loss,   Q_poi = sum Q_machines - q_loss
                       (q_loss is the same 'network loss estimate' set_q itself adds to the target PoI Q to get
                       the machine total), re-written before EVERY load flow of the Q stage.
    WHY      A fixed E fits only the final dispatch. While set_q walks the plant Q to a deep lead / lag target
            (-33 % of P for 0.95 lead) the PoI voltage runs far from the target and the load flow may blow up
            (seen with E = 1.05 at V_POI = 1.05 pu). The machine Q alone must NOT be used as the PoI Q: the
            network loss in between can be large (81 MVAr in the Gadag case), and the error multiplied by X
            gave E 0.056 pu too low and a collapse in the first version of this change.
    """
    def __init__(self, v_target, grid_bus, grid_source_fn, p_target, q_target, rx=None, v_bus=None):
        self.v, self.grid_bus, self.fn = v_target, grid_bus, grid_source_fn
        self.v_bus = v_bus                # bus whose voltage is printed next to E (CTUIL MODIFICATION 2026-10-14)
        self.v_last = None                # V_poi at the last converged load flow
        self.n_lf = 0                     # load flows counted in this pass
        self.q_prev = None                # {(bus, id): Q} of the last converged load flow
        self.pt, self.qt = p_target, q_target
        self.tracked = rx is not None
        if self.tracked:
            self.r, self.x, self.sbase = rx
        self.e_plain = v_target           # plain mode: the whole E
        self.delta = 0.0                  # tracked mode: offset corrected by the pass loop
        self.first = self.last = None
        self.n = 0
        self.p_loss = self.q_loss = None  # machines minus PoI, from the last solved load flow
        self.q_logged = False

    def estimate(self, p_mw, q_mvar):
        """E that would give V_POI for this P and Q (no offset): V - (P R + Q X) / V."""
        return self.v - ((p_mw / self.sbase) * self.r + (q_mvar / self.sbase) * self.x) / self.v

    def begin_pass(self):
        self.first = self.last = None
        self.n = 0
        self.p_loss = self.q_loss = None  # a new pass starts again from the flat base case
        self.q_logged = False
        self.v_last = None
        self.n_lf = 0
        self.q_prev = None

    def start_e(self):
        """E written into the work file before run_case (tracked: estimate for the TARGET P, Q + delta)."""
        e = self.estimate(self.pt, self.qt) + self.delta if self.tracked else self.e_plain
        return min(max(e, E_MIN), E_MAX)

    @staticmethod
    def is_q_stage(ms):
        """set_q freezes the Q of every machine (Qmax = Qmin = commanded Q): that marks the Q stage."""
        return bool(ms) and all(abs(m["qmax"] - m["qmin"]) < 1e-6 for m in ms)

    def apply_now(self):
        """Tracked mode, called before each load flow: write E for the dispatch now in PSS/E."""
        ms = sd.read_machines()
        p_gen, q_gen = sum(m["p"] for m in ms), sum(m["q"] for m in ms)
        q_stage = self.is_q_stage(ms)
        if q_stage and self.p_loss is not None and self.q_loss is not None:
            p_poi, q_poi = p_gen - self.p_loss, q_gen - self.q_loss
            e = self.estimate(p_poi, q_poi) + self.delta
            if not self.q_logged:
                self.q_logged = True
                print(f"[INFO] -- Q stage: machines P {p_gen:.1f} MW, Q {q_gen:.1f} MVAr; network loss "
                      f"{self.p_loss:.1f} MW / {self.q_loss:.1f} MVAr -> PoI P {p_poi:.1f} MW, Q {q_poi:.1f} MVAr "
                      f"-> source E={min(max(e, E_MIN), E_MAX):.4f} pu "
                      f"(V_poi at the previous load flow: "
                      f"{'n/a' if self.v_last is None else format(self.v_last, '.4f')} pu)")
        else:
            e = self.estimate(self.pt, self.qt) + self.delta   # P stage: target PoI P, Q, E fixed
        e = min(max(e, E_MIN), E_MAX)
        _set_grid_source(self.grid_bus, e, self.fn)
        self.first = e if self.first is None else self.first
        self.last = e
        self.n += 1

    def note_solve(self, p_poi, q_poi):
        """After each converged load flow: learn the network losses between machines and the PoI."""
        ms = sd.read_machines()
        self.p_loss = sum(m["p"] for m in ms) - p_poi
        self.q_loss = sum(m["q"] for m in ms) - q_poi

    def shown_e(self):
        """The E in the case as saved: the last one written (tracked) or the plain value."""
        return self.last if (self.tracked and self.last is not None) else self.start_e()

    def correct(self, amount):
        if self.tracked:
            self.delta += amount
        else:
            self.e_plain += amount

    def in_range(self):
        e = self.estimate(self.pt, self.qt) + self.delta if self.tracked else self.e_plain
        return E_MIN <= e <= E_MAX


@contextlib.contextmanager
def _e_follows_dispatch(es, observer=None):
    """Wrap every load flow set_dispatch runs during run_case (P stage, Q stage, rescue steps).

    (CTUIL MODIFICATION 2026-10-14) set_dispatch.py is NOT edited: its own functions look up
    solve_and_measure by name at call time, so replacing sd.solve_and_measure for the duration of
    run_case puts our code around each solve. The original is always put back (finally), so the final
    P / Q re-measure of this file and any other caller see the unchanged function.
      TRACKED mode: first re-writes E for the dispatch about to be solved, afterwards learns the network
                    losses (see _ESource).
      BOTH modes  : prints one line per load flow with the E used and the V_poi it gave, so the PoI voltage
                    can be followed through the P and Q stages. A load flow that does not converge prints
                    its E and the V_poi of the previous converged load flow.
    """
    orig = sd.solve_and_measure

    def _log_ok(stage, e_now, out, tag=""):
        try:
            es.v_last = _read_voltage(es.v_bus)
        except Exception:
            es.v_last = None
        v_txt = "n/a" if es.v_last is None else f"{es.v_last:.4f}"
        print(f"[INFO] -- load flow #{es.n_lf} ({stage} stage){tag}: E={e_now:.4f} pu -> V_poi={v_txt} pu "
              f"(P_poi {out[0]:.1f} MW, Q_poi {out[1]:.1f} MVAr)")
        try:
            es.q_prev = {(m["bus"], m["id"]): m["q"] for m in sd.read_machines()}
        except Exception:
            es.q_prev = None
        if observer is not None:                      # CTUIL 2026-10-14: keep the best solved state seen so far
            observer(out[0], out[1])

    def _step_q_rescue(c, stage, targets):
        """CTUIL MODIFICATION 2026-10-14 (stage two: ADAPTIVE steps): the Q stage jumped from the P-stage state straight
        to the commanded Q and the load flow failed. Retry by moving every machine's Q from the last converged value to
        the commanded value in steps, E re-set for each step. The step starts at 25 % and is HALVED whenever a step
        does not converge (the last converged state is reloaded first); it gives up below 3 %. The commanded values are
        the ones set_q chose (its own estimate loop), so this only helps the load flow get there; it never changes
        the target. Gives the final out tuple, or None if it cannot get there."""
        base = es.q_prev
        if not base:
            return None
        machines = sd.read_machines()
        out, done, step = None, 0.0, 0.25
        good = getattr(es, "tmp_sav", None)               # last converged state of this rescue (saved after each step)
        while done < 1.0 - 1e-9:
            frac = min(1.0, done + step)
            for m in machines:
                key = (m["bus"], m["id"])
                qa = base.get(key, targets[key])
                qi = qa + frac * (targets[key] - qa)
                sd.write_machine(m, q=qi, qmax=qi, qmin=qi)
            if es.tracked:
                es.apply_now()
            e_now = es.last if es.tracked else es.e_plain
            es.n_lf += 1
            try:
                out = orig(c)
            except RuntimeError:
                print(f"[INFO] -- load flow #{es.n_lf} ({stage} stage, Q step to {frac:.0%}): E={e_now:.4f} pu -> "
                      f"DID NOT CONVERGE; halving the step to {step / 2:.1%}")
                step /= 2
                if step < 0.03:
                    return None
                if good and done > 0 and os.path.exists(good):
                    psspy.case(good)                      # back to the last converged state
                continue
            if es.tracked:
                es.note_solve(out[0], out[1])
            _log_ok(stage, e_now, out, tag=f", Q step to {frac:.0%}")
            done = frac
            if good:
                psspy.save(good)
        return out

    def solve_with_e(c):
        if es.tracked:
            es.apply_now()
        es.n_lf += 1
        e_now = es.last if es.tracked else es.e_plain
        try:
            ms_now = sd.read_machines()
            stage = "Q" if es.is_q_stage(ms_now) else "P"
        except Exception:
            ms_now, stage = [], "?"
        try:
            out = orig(c)
        except RuntimeError:
            prev = "n/a" if es.v_last is None else f"{es.v_last:.4f}"
            print(f"[INFO] -- load flow #{es.n_lf} ({stage} stage): E={e_now:.4f} pu -> DID NOT CONVERGE "
                  f"(V_poi at the previous converged load flow: {prev} pu)")
            if stage == "Q" and ms_now:
                print("[INFO] -- retrying the Q stage with Q moved to the commanded values in steps")
                targets = {(m["bus"], m["id"]): m["q"] for m in ms_now}
                out = _step_q_rescue(c, stage, targets)
                if out is not None:
                    return out
            raise
        if es.tracked:
            es.note_solve(out[0], out[1])
        _log_ok(stage, e_now, out)
        return out

    sd.solve_and_measure = solve_with_e
    try:
        yield
    finally:
        sd.solve_and_measure = orig


def _check_base_case(base_sav, grid_bus):
    """Warn (never stop) if the base file does not look like a flat, pre-dispatch case.

    A machine already frozen (Qmax = Qmin) would be taken by set_dispatch as its true rating, which is
    exactly why every pass reloads the BASE case instead of an already dispatched one.
    """
    psspy.case(base_sav)
    frozen = [(m["bus"], m["id"]) for m in sd.read_machines() if abs(m["qmax"] - m["qmin"]) < 1e-6]
    if frozen:
        print(f"[WARNING] -- base case has machines with Qmax = Qmin (already frozen?): {frozen}. "
              f"Use the flat pre-dispatch case as sav_in, otherwise these ratings are taken as real limits.")
    try:                                              # PRECAUTION: busint 'TYPE' not verified on a live session
        ierr, btype = psspy.busint(grid_bus, "TYPE")
        if ierr == 0 and btype != 3:
            print(f"[WARNING] -- grid_bus {grid_bus} is bus type {btype}, not 3 (slack). The source voltage "
                  f"E is written to its plant data; check grid_bus.")
    except Exception:
        pass


def _write_sidecar(path, info):
    """Small json next to the .sav: E_thevenin (needed later, e.g. for fault residual voltage) and results."""
    with open(path, "w", encoding="utf-8") as f:
        json.dump(info, f, indent=2)


def _save_unaccepted_case(out_dir, track, status, reason):
    """Save what is left of a case that was NOT accepted, so it can be inspected. (CTUIL MODIFICATION 2026-10-14)

    Takes    : track - last values of the case (name, work file, pass, E, P, Q, V, targets);
               status - NOT_ACHIEVABLE / NOT_CONVERGED / ERROR; reason - text for the log, summary and json.
    Gives    : path of the saved .sav ("" if none). Never raises: this is a best-effort aid.
    What is saved
        NOT_ACHIEVABLE : the last SOLVED load flow in memory (e.g. the extreme-limit state) if there is one
        NOT_CONVERGED  : the work file of the failing pass (flat case + that pass's source voltage E), the
                         input that did not converge, so it can be re-run; set_dispatch's own
                         non-convergence diagnostics stay in the _work folder
        ERROR          : no .sav
    Always written: <name>_<STATUS>.json with the reason and last P, Q, V, E against their targets.
    The file name carries the status, so it can never be mistaken for an accepted case.
    """
    name = track.get("final_name")
    if not name or status not in STATUS_SUFFIXES:
        return ""
    sav_path = os.path.join(out_dir, f"{name}_{status}.sav")
    saved = False
    try:
        if status == "NOT_ACHIEVABLE" and psspy.solved() == 0:
            psspy.save(sav_path)
            saved = True
    except Exception:
        saved = False
    if not saved:
        work = track.get("work_sav")
        if work and os.path.exists(work):
            try:
                shutil.copyfile(work, sav_path)
                saved = True
            except OSError:
                pass
    try:
        info = {k: track.get(k) for k in ("p_target", "p", "q_target", "q", "v_target", "v", "e", "n", "attempts")}
        info.update(case=name, status=status, reason=reason, saved_file=sav_path if saved else "",
                    made=datetime.now().isoformat(timespec="seconds"))
        _write_sidecar(os.path.join(out_dir, f"{name}_{status}.json"), info)
    except Exception:
        pass
    return sav_path if saved else ""


# ------------------------------------------------------------------------------ one case
# CTUIL MODIFICATION 2026-10-14 (stage one): ONE case is now prepared by SEPARATE, small functions that share a
# plain dict `ctx` (no classes):
#     new_ctx            builds ctx (names, targets, tolerances, best-state record, attempt log)
#     _observe           after every converged load flow: scores P, Q, V and keeps the BEST solved state
#     _dispatch          runs set_dispatch.run_case once on the work file and classifies the outcome
#     step_warm          LADDER step 1: start from the previous pass's solved state (work is not thrown away)
#     step_cold          LADDER step 2 (last fallback): the existing method, flat base case + new E
#     _run_ladder        tries the LADDER steps in order until one gives a solved load flow
#     _run_one_case      the V loop (source voltage E); each pass calls _run_ladder
#     _finish_unaccepted decides BEST_EFFORT (best solved state saved) or lets the failure go up
#     make_result        builds the result dict of the case
# New ladder steps are added later by adding a function and one line to LADDER; nothing else moves.
def new_ctx(spec, base_sav, out_dir, work_root, s, track):
    """Everything one case needs, in one dict. Gives ctx; creates the work folder and removes stale files."""
    tag, v_target = spec["tag"], spec["v_poi"]
    case_name = f"{tag}_V{v_target:.2f}"
    # must equal the name set_dispatch.run_case builds, so the saved file can be found again
    final_name = f"{case_name}_{spec['p_pct']:g}pct_PF{spec['pf']:.2f}{spec['pf_type']}"
    final_sav = os.path.join(out_dir, final_name + ".sav")
    track.update(final_name=final_name, v_target=v_target)
    work_dir = os.path.join(work_root, case_name)
    os.makedirs(work_dir, exist_ok=True)
    work_sav = os.path.join(work_dir, case_name + "_work.sav")

    # stale files of an earlier run must never be mistaken for this run's result
    for stale in ([final_sav, os.path.join(out_dir, final_name + "_report.csv"),
                   os.path.join(out_dir, final_name + ".json")]
                  + [os.path.join(out_dir, f"{final_name}_{st}{ext}") for st in STATUS_SUFFIXES
                     for ext in (".sav", ".json")]):
        if os.path.exists(stale):
            os.remove(stale)

    opts = dict(case_name=case_name, file_choice="New_Set", sav_in=work_sav,
                poi_bus=s["poi_bus"], poi_meas_bus=s["poi_meas_bus"], cq_mw=s["cq_mw"],
                dispatch_pct=spec["p_pct"], pf=spec["pf"], pf_type=spec["pf_type"],
                q_mode=s["q_mode"], svg_pct=s["svg_pct"], tolerance=s["p_tolerance"])
    if s["q_tolerance"] is not None:                  # optional separate Q tolerance (set_dispatch J2)
        opts["q_tolerance"] = s["q_tolerance"]
    c0 = sd.convert_case(dict(opts))
    p_target = c0["cq_mw"] * c0["dispatch_pct"] / 100
    q_target0 = sd.q_for_pf(c0, p_target)
    track.update(p_target=p_target, q_target=q_target0, work_sav=work_sav)
    p_tol = s["p_tolerance"] / 100 * s["cq_mw"]       # MW
    q_tol = (s["q_tolerance"] if s["q_tolerance"] is not None else s["p_tolerance"]) / 100 * s["cq_mw"]
    attempts = []
    track["attempts"] = attempts                      # same list: the failure path can write it to the json
    return dict(spec=spec, tag=tag, case_name=case_name, final_name=final_name, final_sav=final_sav,
                work_dir=work_dir, work_sav=work_sav, warm_sav=os.path.join(work_dir, case_name + "_warm.sav"),
                best_sav=os.path.join(work_dir, case_name + "_best.sav"), base_sav=base_sav, out_dir=out_dir,
                s=s, track=track, opts=opts, c0=c0, c=None, p_target=p_target, q_target0=q_target0,
                p_tol=p_tol, q_tol=q_tol, v_tol=s["v_tolerance"], v_target=v_target, v_bus=s["v_bus"],
                es=None, base_ratings={}, have_warm=False,
                best=dict(score=float("inf")), attempts=attempts, used=0, budget=int(s["attempt_budget"]),
                n=0, last_exc=None, infeasible=None, failed_e=set())


def make_result(ctx, status, p, q, v, e, passes, reason="", sav_file=""):
    """The result dict of a case (one row of seven_cases_summary.csv)."""
    return dict(name=ctx["final_name"], sav_file=sav_file or ctx["final_sav"], p_poi=p, q_poi=q, v_poi=v,
                e_thevenin=e, passes=passes, status=status, reason=reason, p_target=ctx["p_target"], tag=ctx["tag"],
                q_target=sd.q_for_pf(ctx["c0"], p) if p == p else ctx["q_target0"], v_target=ctx["v_target"],
                attempts=len(ctx["attempts"]))


def _score(ctx, p, q, v):
    """How far a state is from ALL three targets, in units of its own tolerance: 1.0 = exactly at a limit,
    <= 1.0 = accepted. max of |dP|/tolP, |dQ|/tolQ, |dV|/tolV, so a state is only as good as its worst quantity."""
    qt = sd.q_for_pf(ctx["c0"], p)
    return max(abs(ctx["p_target"] - p) / ctx["p_tol"], abs(qt - q) / ctx["q_tol"],
               abs(ctx["v_target"] - v) / ctx["v_tol"])


def _observe(ctx, p_poi, q_poi, v=None):
    """After a CONVERGED load flow: keep it if it is the best solved state of this case so far.

    Saves the live case as <case>_best.sav in the work folder. Never raises: this is a safety net."""
    try:
        if v is None:
            v = _read_voltage(ctx["v_bus"])
        score = _score(ctx, p_poi, q_poi, v)
        b = ctx["best"]
        if score < b["score"] - 1e-9 and psspy.solved() == 0:
            psspy.save(ctx["best_sav"])
            b.update(score=score, p=p_poi, q=q_poi, v=v, e=ctx["es"].shown_e(), n=ctx["n"],
                     step=ctx["attempts"][-1]["step"] if ctx["attempts"] else "first attempt")
    except Exception:
        pass


def _dispatch(ctx):
    """Run set_dispatch.run_case ONCE on the work file. Gives 'SOLVED', 'INFEASIBLE' or 'FAILED'.

    SOLVED     the case was dispatched and saved by run_case (P, then Q)
    INFEASIBLE set_dispatch proved the target unreachable with a SOLVED extreme state (ctx['infeasible'])
    FAILED     a load flow or a loop did not converge (ctx['last_exc'])
    A wrong-bus input error (negative P at the PoI) is a real error and goes up unchanged."""
    es = ctx["es"]
    ctx["c"] = c = sd.convert_case(dict(ctx["opts"]))  # fresh dict every attempt: run_case adds private keys to it
    try:
        with _e_follows_dispatch(es, lambda p, q: _observe(ctx, p, q)):
            sd.run_case(c)
    except sd.InfeasibleTargetError as exc:
        ctx["infeasible"] = exc
        return "INFEASIBLE"
    except CaseFailed:
        raise
    except (RuntimeError, ValueError) as exc:
        if "negative" in str(exc):
            raise
        ctx["last_exc"] = exc
        print(f"[WARNING] -- {ctx['case_name']} pass {ctx['n']}: this attempt failed: {type(exc).__name__}: {exc}")
        return "FAILED"
    if es.tracked:
        print(f"[INFO] -- {ctx['case_name']} pass {ctx['n']}: E followed the dispatch over {es.n} load flows, "
              f"from {es.first:.4f} to {es.last:.4f} pu (offset delta {es.delta:+.4f}); "
              f"V_poi at the last load flow {'n/a' if es.v_last is None else format(es.v_last, '.4f')} pu.")
    return "SOLVED"


def step_warm(ctx):
    """LADDER step: start from the previous pass's SOLVED state instead of the flat case. (stage one)

    The previous pass already moved P, Q (and so the losses) close to the targets; only E changed. The real
    Qmax / Qmin of every machine are put back from the base case (the saved case has them frozen), the
    machines keep their Q as starting values, and the new E is written. Gives 'SKIP' when there is no
    previous solved state (first pass) or the switch is off."""
    s = ctx["s"]
    if not s["use_warm_start"] or not ctx["have_warm"] or not os.path.exists(ctx["warm_sav"]):
        return "SKIP"
    es = ctx["es"]
    es.begin_pass()
    psspy.case(ctx["warm_sav"])
    for m in sd.read_machines():
        b = ctx["base_ratings"].get((m["bus"], m["id"]))
        if b:
            sd.write_machine(m, q=m["q"], qmax=b["qmax"], qmin=b["qmin"])
    _set_grid_source(s["grid_bus"], es.start_e(), s["grid_source_fn"])
    psspy.save(ctx["work_sav"])
    print(f"[INFO] -- {ctx['case_name']} pass {ctx['n']}/{s['max_passes']}: WARM start from the previous solved "
          f"state (real Q limits restored, Q kept as starting values), source E={es.start_e():.4f} pu"
          f"{' (then following the dispatch)' if es.tracked else ''}")
    ctx["track"].update(e=es.start_e(), n=ctx["n"])
    return _dispatch(ctx)


def step_cold(ctx):
    """LADDER step (LAST FALLBACK, the method used before stage one): flat base case + new E, P then Q from scratch."""
    s, es = ctx["s"], ctx["es"]
    es.begin_pass()
    psspy.case(ctx["base_sav"])
    try:                                              # V_poi of the flat base case, before E is changed
        v_base_txt = f"{_read_voltage(ctx['v_bus']):.4f}"
    except Exception:
        v_base_txt = "n/a"
    _set_grid_source(s["grid_bus"], es.start_e(), s["grid_source_fn"])
    psspy.save(ctx["work_sav"])
    print(f"[INFO] -- {ctx['case_name']} pass {ctx['n']}/{s['max_passes']}: COLD start, dispatching from the flat "
          f"base case with source E={es.start_e():.4f} pu{' (then following the dispatch)' if es.tracked else ''} "
          f"(target V_POI={ctx['v_target']:.4f}; V_poi of the base case before the E change: {v_base_txt} pu)")
    ctx["track"].update(e=es.start_e(), n=ctx["n"])
    out = _dispatch(ctx)
    if out == "FAILED":
        ctx["failed_e"].add(round(es.start_e(), 4))       # the E shift step must not repeat this value
    return out


def step_e_ramp(ctx):
    """LADDER step (stage two, INCREMENTS): reach the start E from the flat case in small steps. (CTUIL 2026-10-14)

    The flat base case is solved at its own source voltage. E is then moved towards the start value in steps of
    e_ramp_step (default 0.02 pu), each step solved from the previous converged one; a step that does not converge is
    HALVED (the last converged state is reloaded first) down to 0.002 pu. The result is a SOLVED case at the start E,
    which is the input of run_case, so the P and Q stages begin from a converged network instead of a big jump.
    'SKIP' when the start E is within one step of the base case's E (nothing to ramp), when no attempt of this pass
    has failed yet, or when the ramp already ran in this pass."""
    s, es = ctx["s"], ctx["es"]
    if not s["use_e_ramp"]:
        return "SKIP"
    # recovery only (the user: the ramp slowed normal passes down): runs when an attempt of THIS pass has failed,
    # and at most once per pass
    failed_here = any(a["pass_n"] == ctx["n"] and a["outcome"] == "FAILED" for a in ctx["attempts"][:-1])
    if not failed_here or ctx.get("ramp_pass") == ctx["n"]:
        return "SKIP"
    ctx["ramp_pass"] = ctx["n"]
    es.begin_pass()
    psspy.case(ctx["base_sav"])
    e_goal = es.start_e()
    try:
        e_now = _read_voltage(s["grid_bus"])
    except Exception:
        return "SKIP"
    if abs(e_goal - e_now) <= s["e_ramp_step"]:
        return "SKIP"
    ramp_sav = os.path.join(ctx["work_dir"], ctx["case_name"] + "_ramp.sav")
    step, good_e = s["e_ramp_step"], e_now
    print(f"[INFO] -- {ctx['case_name']} pass {ctx['n']}: E RAMP from the flat case, E {e_now:.4f} -> {e_goal:.4f} pu "
          f"in steps of {step:.3f} pu")
    try:
        sd.solve_and_measure(ctx["c0"])                   # the flat case itself must solve first
        psspy.save(ramp_sav)
    except RuntimeError:
        print("[INFO] -- E ramp: the flat base case itself did not solve -- step skipped.")
        return "FAILED"
    while abs(e_goal - good_e) > 1e-6:
        nxt = good_e + max(-step, min(step, e_goal - good_e))
        _set_grid_source(s["grid_bus"], nxt, s["grid_source_fn"])
        try:
            out = sd.solve_and_measure(ctx["c0"])
        except RuntimeError:
            step /= 2
            print(f"[INFO] -- E ramp: E={nxt:.4f} pu did not converge; step halved to {step:.4f} pu")
            if step < 0.002:
                return "FAILED"
            psspy.case(ramp_sav)
            continue
        good_e = nxt
        psspy.save(ramp_sav)
        print(f"[INFO] -- E ramp: E={nxt:.4f} pu -> V_poi={_read_voltage(ctx['v_bus']):.4f} pu converged")
    psspy.save(ctx["work_sav"])
    ctx["track"].update(e=es.start_e(), n=ctx["n"])
    print(f"[INFO] -- {ctx['case_name']} pass {ctx['n']}/{s['max_passes']}: RAMP start, source E={es.start_e():.4f} pu reached "
          f"in a solved case; dispatching from it")
    out = _dispatch(ctx)
    if out == "FAILED":
        ctx["failed_e"].add(round(es.start_e(), 4))
    return out


def step_e_shift(ctx):
    """LADDER step (stage two, small EXTREMES): cold start again with the start E moved by +-0.01, +-0.02 ... pu.

    (CTUIL 2026-10-14) A start E that does not converge is often just on the wrong side of a cliff. Shifts are
    tried in the order +0.01, -0.01, +0.02, -0.02 ... up to e_shift_max (0.05); an E that already failed in this
    case is skipped and an E outside [E_MIN, E_MAX] is not tried. The first shift that converges stays in the
    offset (es.correct), so the V loop carries on from there.
    Runs only when the computed start E has already FAILED in this pass (recorded by the ramp or the cold start), so a
    normal pass never starts from a shifted E. It is in LADDER twice (after the ramp and after the cold start); E values
    that already failed are skipped, so nothing is tried twice."""
    s, es = ctx["s"], ctx["es"]
    if not s["use_e_shift"]:
        return "SKIP"
    if round(es.start_e(), 4) not in ctx["failed_e"]:
        return "SKIP"                                     # the computed start E has not failed yet: nothing to shift away from
    k, shifts = 1, []
    while k * 0.01 <= s["e_shift_max"] + 1e-9:
        shifts += [k * 0.01, -k * 0.01]
        k += 1
    tried = 0
    for sh in shifts:
        es.correct(sh)
        if not es.in_range() or round(es.start_e(), 4) in ctx["failed_e"]:
            es.correct(-sh)
            continue
        tried += 1
        es.begin_pass()
        psspy.case(ctx["base_sav"])
        _set_grid_source(s["grid_bus"], es.start_e(), s["grid_source_fn"])
        psspy.save(ctx["work_sav"])
        print(f"[INFO] -- {ctx['case_name']} pass {ctx['n']}/{s['max_passes']}: E SHIFT {sh:+.2f} pu, cold start with "
              f"source E={es.start_e():.4f} pu")
        ctx["track"].update(e=es.start_e(), n=ctx["n"])
        out = _dispatch(ctx)
        if out != "FAILED":
            return out
        ctx["failed_e"].add(round(es.start_e(), 4))
        es.correct(-sh)
    return "FAILED" if tried else "SKIP"


# The attempts of ONE pass, in this order. Increments / warm starts first, the existing method last.
# To add a step: write step_xxx(ctx) -> 'SKIP' | 'SOLVED' | 'INFEASIBLE' | 'FAILED' and add one line here.
LADDER = [
    ("warm start", step_warm),                      # 1. previous solved state, only E changes
    ("E ramp after a failed warm start", step_e_ramp),  # 2. recovery only: skipped unless an attempt of this pass failed
    ("cold start (existing method)", step_cold),    # 3. the method used before (first choice on the first pass)
    ("E ramp after a failed cold start", step_e_ramp),  # 4. recovery: E moved in small steps (halved on failure)
    ("E shift +-0.01 steps", step_e_shift),         # 5. LAST: other start values of E, only if the computed E failed
]


def _run_ladder(ctx):
    """Try the LADDER steps in order for the current pass. Gives 'SOLVED', 'INFEASIBLE', 'FAILED' or 'BUDGET'."""
    for label, fn in LADDER:
        if ctx["used"] >= ctx["budget"]:
            print(f"[WARNING] -- {ctx['case_name']}: attempt budget of {ctx['budget']} used up.")
            return "BUDGET"
        ctx["attempts"].append(dict(pass_n=ctx["n"], step=label, outcome="running"))
        out = fn(ctx)
        if out == "SKIP":
            ctx["attempts"].pop()
            continue
        ctx["used"] += 1
        ctx["attempts"][-1].update(outcome=out, e=round(ctx["es"].shown_e(), 4))
        print(f"[INFO] -- {ctx['case_name']} pass {ctx['n']} attempt {ctx['used']} ({label}): {out}")
        if out in ("SOLVED", "INFEASIBLE"):
            return out
    return "FAILED"


def _finish_unaccepted(ctx, exc):
    """A case could not be accepted. If a SOLVED state was seen, save the BEST one as <name>_BEST_EFFORT.sav
    and return a BEST_EFFORT result; otherwise let the original failure go up (NOT_ACHIEVABLE / NOT_CONVERGED /
    ERROR, handled and saved by the caller as before).

    Never best-effort: InfeasibleTargetError (proven unreachable -> NOT_ACHIEVABLE with its extreme state) and
    ERROR (bad input)."""
    b = ctx["best"]
    if (isinstance(exc, sd.InfeasibleTargetError) or (isinstance(exc, CaseFailed) and exc.status == "ERROR")
            or b["score"] == float("inf") or not ctx["s"]["save_best_effort"] or not os.path.exists(ctx["best_sav"])):
        raise exc
    name, out_dir = ctx["final_name"], ctx["out_dir"]
    sav = os.path.join(out_dir, f"{name}_BEST_EFFORT.sav")
    shutil.copyfile(ctx["best_sav"], sav)
    for stale in (ctx["final_sav"], os.path.join(out_dir, name + "_report.csv"), os.path.join(out_dir, name + ".json")):
        if os.path.exists(stale):                     # an unaccepted case must leave no normal-named file
            os.remove(stale)
    qt = sd.q_for_pf(ctx["c0"], b["p"])
    reason = (f"{type(exc).__name__}: {exc} | BEST solved state saved (found in pass {b['n']}, {b['step']}): "
              f"P {b['p']:.2f} MW (target {ctx['p_target']:.2f}), Q {b['q']:.2f} MVAr (target {qt:.2f}), "
              f"V {b['v']:.4f} pu (target {ctx['v_target']:.4f}); worst deviation {b['score']:.2f} x its tolerance")
    _write_sidecar(os.path.join(out_dir, f"{name}_BEST_EFFORT.json"),
                   dict(case=name, status="BEST_EFFORT", reason=reason, saved_file=sav, p_target=ctx["p_target"],
                        p=b["p"], q_target=qt, q=b["q"], v_target=ctx["v_target"], v=b["v"], e=b["e"],
                        worst_deviation_in_tolerances=b["score"], attempts=ctx["attempts"],
                        made=datetime.now().isoformat(timespec="seconds")))
    print(f"[RESULT] -- {name} BEST_EFFORT: {reason}")
    return make_result(ctx, "BEST_EFFORT", b["p"], b["q"], b["v"], b["e"], ctx["n"], reason, sav)


def _run_one_case(spec, base_sav, out_dir, work_root, s, track):
    """Prepare ONE case: the V loop (source voltage E) described at the top of this file.

    Takes    : spec - one entry of SEVEN_CASES; base_sav - absolute path of the flat base case;
               out_dir / work_root - folders; s - the settings dict of prepare_seven_cases;
               track - dict filled with the last values (used by the caller when the case fails).
    Gives    : result dict with status "OK" (all of P, Q, V within tolerance) or "BEST_EFFORT" (attempts used up,
               the best SOLVED state saved). Raises CaseFailed / InfeasibleTargetError / RuntimeError for
               NOT_ACHIEVABLE / NOT_CONVERGED / ERROR -- the caller records the failure and goes on.
    """
    ctx = new_ctx(spec, base_sav, out_dir, work_root, s, track)
    try:
        return _v_loop(ctx)
    except Exception as exc:                          # CTUIL MODIFICATION 2026-10-14: best solved state is always saved
        return _finish_unaccepted(ctx, exc)


def _v_loop(ctx):
    """The pass loop. Each pass: ladder (P then Q), then V is read AFTER P and Q are final and all three are checked."""
    s, spec, track = ctx["s"], ctx["spec"], ctx["track"]
    case_name, final_name, tag = ctx["case_name"], ctx["final_name"], ctx["tag"]
    p_target, p_tol, q_tol, v_tol = ctx["p_target"], ctx["p_tol"], ctx["q_tol"], ctx["v_tol"]
    v_target, v_bus, base_sav = ctx["v_target"], ctx["v_bus"], ctx["base_sav"]

    print(f"\n[INFO] ===== {final_name}: P {p_target:.2f} MW, PF {spec['pf']:.2f} {spec['pf_type']}, "
          f"V_POI {v_target:.4f} pu (tolerances: P {p_tol:.2f} MW, Q {q_tol:.2f} MVAr, V {v_tol:.4f} pu) =====")

    psspy.case(base_sav)
    ctx["base_ratings"] = {(m["bus"], m["id"]): m for m in sd.read_machines()}   # true Qmax / Qmin, for warm starts
    rx = None
    if spec["pf"] < UPF_PF:                           # Q not zero: E follows the dispatch (see _ESource)
        rx = _read_grid_rx(s["grid_bus"], s["grid_to_bus"], s["grid_circuit_id"], s["grid_rx_pu"])
        if rx is None:
            print(f"[WARNING] -- {case_name}: grid R, X not available, E will NOT follow the dispatch (fixed E per "
                  f"pass, may not converge for deep lead/lag). Give grid_to_bus or grid_rx_pu.")
        else:
            print(f"[INFO] -- {case_name}: E follows the dispatch, E = V - (P R + Q X)/V + delta, with "
                  f"R={rx[0]:.5f} X={rx[1]:.5f} pu on {rx[2]:g} MVA (Q target {ctx['q_target0']:.1f} MVAr).")
    else:
        print(f"[INFO] -- {case_name}: unity power factor (Q = 0), no estimate of E needed; E starts at V_POI.")
    es = ctx["es"] = _ESource(v_target, s["grid_bus"], s["grid_source_fn"], p_target, ctx["q_target0"], rx, v_bus=v_bus)
    es.tmp_sav = os.path.join(ctx["work_dir"], case_name + "_qstep.sav")   # CTUIL 2026-10-14: adaptive Q steps
    v_step, prev_err, last_infeasible, last_v = 1.0, None, None, float("nan")
    # damping: the step halves every time the voltage error changes sign (see dispatch_adapter.py, 2026-10-03)

    for n in range(1, s["max_passes"] + 1):
        ctx["n"] = n
        # 1-3. ladder: warm start first, the existing cold start (flat base + E) last; P then Q inside run_case.
        # An infeasible target is judged only at the RIGHT voltage.
        outcome = _run_ladder(ctx)
        if outcome in ("FAILED", "BUDGET"):
            why = (f"{type(ctx['last_exc']).__name__}: {ctx['last_exc']}" if ctx["last_exc"] is not None else "no detail")
            raise CaseFailed(f"pass {n}: " + ("attempt budget used up" if outcome == "BUDGET" else
                             f"every attempt of the ladder failed ({why})"), status="NOT_CONVERGED")
        if outcome == "INFEASIBLE":
            last_infeasible = inf_exc = ctx["infeasible"]
            v = last_v = _read_voltage(v_bus)                  # live state = the solved extreme-limit load flow
            track.update(v=v)
            _observe(ctx, inf_exc.p_poi, inf_exc.q_poi, v)     # a SOLVED state: candidate for the best-effort file
            err = v_target - v
            track.update(e=es.shown_e())
            print(f"[INFO] -- {case_name} pass {n} (extreme-limit state, target not met): E={es.shown_e():.4f} pu "
                  f"-> V_POI={v:.4f} pu (target {v_target:.4f})")
            if abs(err) <= v_tol:
                print(f"[RESULT] -- extreme-limit state is at the required PoI voltage: the target is "
                      f"genuinely not achievable.")
                raise inf_exc
            if prev_err is not None and (err > 0) != (prev_err > 0):
                v_step *= 0.5
            prev_err = err
            es.correct(v_step * err)
            if not es.in_range():
                raise CaseFailed(f"source voltage E={es.start_e():.4f} pu left [{E_MIN}, {E_MAX}] while looking for "
                                 f"V_POI={v_target:.4f} pu")
            continue
        last_infeasible = None
        c = ctx["c"]
        if os.path.exists(ctx["final_sav"]):          # this pass's solved state = the warm start of the next pass
            shutil.copyfile(ctx["final_sav"], ctx["warm_sav"])
            ctx["have_warm"] = True

        # 4-5. V is read AFTER P and Q are final; P and Q are measured again in this same solved state
        p_poi, q_poi, _ = sd.solve_and_measure(c)
        v = last_v = _read_voltage(v_bus)
        q_target = sd.q_for_pf(c, p_poi)
        p_ok = abs(p_target - p_poi) <= p_tol
        q_ok = abs(q_target - q_poi) <= q_tol
        v_ok = abs(v_target - v) <= v_tol
        track.update(p=p_poi, q=q_poi, q_target=q_target, v=v, e=es.shown_e())
        _observe(ctx, p_poi, q_poi, v)
        print(f"[INFO] -- {case_name} pass {n} check after V: "
              f"P {p_poi:.2f} MW (target {p_target:.2f}) {'OK' if p_ok else 'NOT OK'} | "
              f"Q {q_poi:.2f} MVAr (target {q_target:.2f}) {'OK' if q_ok else 'NOT OK'} | "
              f"V {v:.4f} pu (target {v_target:.4f}, E={es.shown_e():.4f}) {'OK' if v_ok else 'NOT OK'}")

        if p_ok and q_ok and v_ok:
            if not os.path.exists(ctx["final_sav"]):
                raise CaseFailed(f"expected file {ctx['final_sav']} was not written by set_dispatch", status="ERROR")
            info = dict(case=final_name, sav_file=ctx["final_sav"], p_target_mw=p_target, p_poi_mw=p_poi,
                        q_target_mvar=q_target, q_poi_mvar=q_poi, v_target_pu=v_target, v_poi_pu=v,
                        e_thevenin_pu=es.shown_e(), e_follows_dispatch=es.tracked,
                        e_offset_delta=es.delta if es.tracked else None,
                        passes=n, grid_bus=s["grid_bus"], v_bus=v_bus,
                        attempts=ctx["attempts"],
                        signature=_signature(base_sav, s),
                        made=datetime.now().isoformat(timespec="seconds"))
            _write_sidecar(os.path.join(ctx["out_dir"], final_name + ".json"), info)
            print(f"[RESULT] -- {final_name} ACCEPTED after {n} pass(es), {len(ctx['attempts'])} attempt(s): "
                  f"P, Q and V all within tolerance.")
            for tidy in (ctx["work_sav"], ctx["warm_sav"], ctx["best_sav"]):   # no longer needed; failed cases keep theirs
                try:
                    os.remove(tidy)
                except OSError:
                    pass
            try:
                os.rmdir(ctx["work_dir"])             # only succeeds if no debug files are left in it
            except OSError:
                pass
            return make_result(ctx, "OK", p_poi, q_poi, v, es.shown_e(), n)

        if v_ok:
            # V is right but P or Q is not: changing E cannot fix that (set_dispatch's own rounds ended),
            # so repeating would only repeat the same state.
            raise CaseFailed(f"V is within tolerance but P/Q are not (P {p_poi:.2f} vs {p_target:.2f} MW, "
                             f"Q {q_poi:.2f} vs {q_target:.2f} MVAr); see the set_dispatch report above")

        # V off -> correct E and set P, Q, V all again (next pass)
        err = v_target - v
        print(f"[INFO] -- {case_name} pass {n} is PROVISIONAL (V off target): correcting E and repeating "
              f"P, Q and V; only a pass with all three within tolerance counts.")
        if prev_err is not None and (err > 0) != (prev_err > 0):
            v_step *= 0.5
        prev_err = err
        es.correct(v_step * err)
        if not es.in_range():
            raise CaseFailed(f"source voltage E={es.start_e():.4f} pu left [{E_MIN}, {E_MAX}] while looking for "
                             f"V_POI={v_target:.4f} pu")

    if last_infeasible is not None:
        print(f"[RESULT] -- search ended without a converged feasible pass; the last pass ran at "
              f"V_POI={last_v:.4f} pu (required {v_target:.4f}). Earlier passes at other voltages "
              f"are NOT valid results.")
        raise last_infeasible
    raise CaseFailed(f"P, Q and V did not all meet their thresholds within {s['max_passes']} passes "
                     f"(last V {last_v:.4f} pu vs {v_target:.4f})", status="NOT_CONVERGED")


def _write_summary(out_dir, results, tag_order):
    """Write seven_cases_summary.csv, KEEPING the rows of cases not run this time. (CTUIL MODIFICATION 2026-10-14)

    A run of only C4 replaces the C4 row and leaves the other rows from earlier runs as they are.
    """
    fields = ["tag", "name", "status", "reason", "passes", "p_target", "p_poi", "q_target", "q_poi",
              "v_target", "v_poi", "e_thevenin", "attempts", "sav_file"]
    path = os.path.join(out_dir, SUMMARY_CSV)
    new_rows = {r["tag"]: {k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items() if k in fields}
                for r in results}
    old_rows = {}
    if os.path.exists(path):
        try:
            with open(path, newline="", encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    tag = row.get("tag") or row.get("name", "").split("_")[0]
                    if tag and tag not in new_rows:
                        row["tag"] = tag
                        old_rows[tag] = row
        except OSError:
            pass
    merged = {**old_rows, **new_rows}
    order = {t: k for k, t in enumerate(tag_order)}
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for tag in sorted(merged, key=lambda t: order.get(t, 999)):
            w.writerow({k: merged[tag].get(k, "") for k in fields})


def _signature(base_sav, s):
    """Settings a case was built with. (CTUIL MODIFICATION 2026-10-14)

    Stored in the .json of every accepted case. With only_missing_or_failed an existing accepted case is
    kept ONLY if this signature is unchanged, so a case built from another base file or with other
    tolerances is never kept silently. The base file is identified by path, size and modification time.
    """
    sig = dict(base=os.path.normcase(base_sav), base_size=os.path.getsize(base_sav),
               base_mtime=int(os.path.getmtime(base_sav)), cq_mw=s["cq_mw"], poi_bus=s["poi_bus"],
               poi_meas_bus=s["poi_meas_bus"], grid_bus=s["grid_bus"], v_bus=s["v_bus"], q_mode=s["q_mode"],
               svg_pct=s["svg_pct"], p_tolerance=s["p_tolerance"], q_tolerance=s["q_tolerance"],
               v_tolerance=s["v_tolerance"])
    return json.loads(json.dumps(sig))                # same types as after a save / load


def _check_folder(spec, out_dir, sig):
    """What is already in the folder for this case? (CTUIL MODIFICATION 2026-10-14)

    Takes    : spec - one case; out_dir - output folder; sig - signature of the current settings.
    Gives    : (needs_preparing, why, kept_result)
               needs_preparing - False only for an accepted case built with the SAME settings
               why             - "missing", "previous run NOT_ACHIEVABLE", "previous run NOT_CONVERGED",
                                 "settings changed since it was built", or "already prepared"
               kept_result     - result dict (for the summary) when the case is kept, else None
    """
    name = f"{spec['tag']}_V{spec['v_poi']:.2f}_{spec['p_pct']:g}pct_PF{spec['pf']:.2f}{spec['pf_type']}"
    sav, js = os.path.join(out_dir, name + ".sav"), os.path.join(out_dir, name + ".json")
    if os.path.exists(sav) and os.path.exists(js):
        try:
            with open(js, encoding="utf-8") as f:
                info = json.load(f)
        except (OSError, ValueError):
            return True, "its .json cannot be read", None
        if info.get("signature") != sig:
            return True, "settings changed since it was built (base case, tolerances, buses ...)", None
        return False, "already prepared", dict(
            name=name, tag=spec["tag"], status="OK", reason="kept: already prepared with the same settings",
            passes=info.get("passes", ""), p_target=info.get("p_target_mw", ""), p_poi=info.get("p_poi_mw", ""),
            q_target=info.get("q_target_mvar", ""), q_poi=info.get("q_poi_mvar", ""),
            v_target=info.get("v_target_pu", ""), v_poi=info.get("v_poi_pu", ""),
            e_thevenin=info.get("e_thevenin_pu", ""), sav_file=sav)
    for st in STATUS_SUFFIXES:
        if os.path.exists(os.path.join(out_dir, f"{name}_{st}.sav")) or os.path.exists(os.path.join(out_dir, f"{name}_{st}.json")):
            return True, f"previous run {st}", None
    return True, "missing", None


def _select_cases(all_cases, run_only):
    """Pick the cases to prepare. (CTUIL MODIFICATION 2026-10-14)

    Takes    : all_cases - list like SEVEN_CASES; run_only - None (all) or a list of tags ("C4"), case
               numbers (4, 1-based position) or case names ("C4_V1.00").
    Gives    : the chosen specs in their original order (duplicates removed).
    Stops    : ValueError naming every entry that matches no case, so a typo never silently skips a case.
    """
    if run_only is None:
        return list(all_cases)
    if isinstance(run_only, (str, int)):
        run_only = [run_only]
    chosen, unknown = [], []
    for item in run_only:
        hit = None
        for k, sp in enumerate(all_cases, start=1):
            name = f"{sp['tag']}_V{sp['v_poi']:.2f}"
            if (isinstance(item, int) and item == k) or (isinstance(item, str) and item.strip().upper() in (sp["tag"].upper(), name.upper())):
                hit = sp
                break
        if hit is None:
            unknown.append(item)
        elif hit not in chosen:
            chosen.append(hit)
    if unknown:
        valid = ", ".join(sp["tag"] for sp in all_cases)
        raise ValueError(f"run_only entries not found: {unknown}. Valid tags: {valid} (or case numbers 1-{len(all_cases)}).")
    return [sp for sp in all_cases if sp in chosen]


# ------------------------------------------------------------------------------ the function to call
def prepare_seven_cases(sav_in, poi_bus, poi_meas_bus, grid_bus, cq_mw, output_dir="seven_cases",
                        cases=None, run_only=None, only_missing_or_failed=True, q_mode="svg_first", svg_pct=100.0, p_tolerance=0.5, q_tolerance=None,
                        v_tolerance=V_TOLERANCE_DEFAULT, v_bus=None, circuit_id="1",
                        grid_to_bus=None, grid_circuit_id="1", grid_rx_pu=None, max_passes=V_MAX_PASSES,
                        stop_on_error=False, init_psse=True, grid_source_fn=None,
                        use_warm_start=True, attempt_budget=ATTEMPT_BUDGET_DEFAULT, capacity_limited=True,
                        save_best_effort=True, p_tighten=0.1, p_aim=0.2, p_max_search=True,
                        use_e_ramp=True, use_e_shift=True, e_ramp_step=0.02, e_shift_max=0.05):
    """Build the seven dispatched cases and save them in output_dir. Independent of the MTB pipeline.

    Takes    : sav_in       - the FLAT pre-dispatch base case (grid impedance already in it); never modified
               poi_bus, poi_meas_bus - as in set_dispatch (measurement line, circuit_id = its circuit)
               grid_bus     - bus of the slack / grid generator whose scheduled voltage E is varied
               cq_mw        - connectivity quantum; P target = cq_mw x P% / 100
               output_dir   - folder for the seven .sav files (created if missing)
               cases        - list like SEVEN_CASES (default: the seven)
               run_only     - (CTUIL MODIFICATION 2026-10-14) prepare only some of the cases, e.g.
                              run_only=["C4", "C6"] or [4, 6] (case number) or ["C4_V1.00"]. Default None = all.
                              Only the chosen cases are touched: files, json and summary rows of the others
                              stay as they are, so a failed case can be re-run alone.
               only_missing_or_failed - (CTUIL MODIFICATION 2026-10-14) default True. The output folder is checked
                              first and only the cases that are missing, NOT_CONVERGED, NOT_ACHIEVABLE, or whose
                              accepted file was built with different settings (base case, tolerances, buses)
                              are prepared; accepted cases are kept and listed in the summary. False = every
                              selected case is prepared again. Works together with run_only (applies within it).
               q_mode, svg_pct - as in set_dispatch
               p_tolerance  - % of cq_mw for P (and for Q when q_tolerance is None), as in set_dispatch
               q_tolerance  - optional separate % of cq_mw for Q
               v_tolerance  - pu, PoI voltage threshold (default 0.002)
               v_bus        - bus whose voltage is controlled (default poi_bus)
               grid_to_bus, grid_circuit_id - the Thevenin (grid impedance) branch grid_bus -> grid_to_bus, i.e.
                              Grid_impedance_branch_to_bus / its circuit id in the MTB settings. Optional, but
                              without it (or grid_rx_pu) the E estimate is not possible: cases with Q not zero
                              (0.95 lead / lag) then keep one fixed E per pass. With it E is set from
                              V - (P R + Q X)/V before every load flow of the P and Q stages.
                              Not needed for unity power factor cases (Q = 0).
               grid_rx_pu   - (R, X) of that branch in pu on the system MVA base, given directly; use it if
                              the branch cannot be read (grid_to_bus then not needed)
               max_passes   - source-voltage passes per case (default 25)
               stop_on_error - True: stop at the first failed case; False: record it and go on
               init_psse    - True: psseinit first (right when run on its own). False: PSS/E is already
                              initialised by the caller (psseinit would wipe a case already loaded).
               grid_source_fn - optional hook f(psspy, e_pu) to write E some other way
               use_warm_start - (CTUIL 2026-10-14) True: pass 2 onward starts from the previous pass's solved state,
                              the cold start from the flat base case stays as the last fallback. False: cold only.
               attempt_budget - max ladder attempts per case (default 60); then the best solved state is saved.
               capacity_limited - (CTUIL 2026-10-14, needs the edited set_dispatch.py) True: a target slightly above
                              the installed Pmax is accepted when, with every inverter at Pmax and Q set for the PF,
                              P at the PoI is still within the P tolerance.
               p_tighten    - (CTUIL 2026-10-14, needs the edited set_dispatch.py) P inside the tolerance is improved with the
                              inverter headroom while |P error| > p_tighten x tolerance (default 0.1; 0 = off).
               p_aim        - (CTUIL 2026-10-14) preferred side: P is aimed slightly ABOVE the target, p_aim x tolerance above it
                              (default 0.2); P inside [target, target + 2 x that] is left alone. 0 = aim at the target.
               use_e_ramp   - (CTUIL 2026-10-14, stage two) retry a failed pass by moving E from the flat case to its start
                              value in small steps (e_ramp_step pu, halved on failure) before anything else.
               use_e_shift  - retry with the start E moved by +-0.01 pu steps up to e_shift_max (0.05); failed E skipped.
               save_best_effort - True: a case that cannot be accepted but has a solved state is saved as
                              <name>_BEST_EFFORT.sav (status BEST_EFFORT); False: the older NOT_CONVERGED behaviour.
    Gives    : list of result dicts, one per case (status "OK" or "FAILED: <why>"). Also writes
               seven_cases_summary.csv in output_dir.
    Calls    : _check_base_case, _run_one_case.
    """
    base_sav = os.path.abspath(sav_in)
    if not os.path.exists(base_sav):
        raise FileNotFoundError(f"base case not found: {base_sav}")
    out_dir = os.path.abspath(output_dir)
    work_root = os.path.join(out_dir, "_work")
    os.makedirs(work_root, exist_ok=True)
    s = dict(poi_bus=poi_bus, poi_meas_bus=poi_meas_bus, grid_bus=grid_bus, cq_mw=float(cq_mw),
             q_mode=q_mode, svg_pct=svg_pct, p_tolerance=float(p_tolerance), q_tolerance=q_tolerance,
             v_tolerance=float(v_tolerance), v_bus=poi_bus if v_bus is None else v_bus,
             grid_to_bus=grid_to_bus, grid_circuit_id=grid_circuit_id, grid_rx_pu=grid_rx_pu,
             max_passes=int(max_passes),
             grid_source_fn=grid_source_fn, use_warm_start=bool(use_warm_start),
             attempt_budget=int(attempt_budget), save_best_effort=bool(save_best_effort),
             use_e_ramp=bool(use_e_ramp), use_e_shift=bool(use_e_shift), e_ramp_step=float(e_ramp_step),
             e_shift_max=float(e_shift_max))
    sd.P_TIGHTEN_AIM = float(p_aim)
    sd.P_MAX_SEARCH = bool(p_max_search)      # CTUIL 2026-10-14 (S12): last option of the P loop
    sd.P_TIGHTEN_FRACTION = float(p_tighten)          # CTUIL 2026-10-14: read by the edited set_dispatch.run_case only
    sd.CAPACITY_LIMITED_MODE = bool(capacity_limited)  # CTUIL 2026-10-14: read by the edited set_dispatch.set_p only
    sd.CKT = str(circuit_id)                          # measurement line circuit id used by set_dispatch

    selected = _select_cases(cases or SEVEN_CASES, run_only)
    kept = []                                         # accepted cases found in the folder and not rebuilt
    if only_missing_or_failed:
        sig = _signature(base_sav, s)
        to_run = []
        for spec in selected:
            needs, why, kept_result = _check_folder(spec, out_dir, sig)
            label = f"{spec['tag']}_V{spec['v_poi']:.2f}"
            if needs:
                print(f"[INFO] -- {label}: will be prepared ({why})")
                to_run.append(spec)
            else:
                print(f"[INFO] -- {label}: kept ({why}), not prepared again")
                kept.append(kept_result)
        selected = to_run
        if not selected:
            print("[RESULT] -- nothing to prepare: every selected case is already prepared with the current settings. "
                  "(Use only_missing_or_failed=False to force a rebuild.)")
            _write_summary(out_dir, kept, [sp["tag"] for sp in (cases or SEVEN_CASES)])
            return kept
    if init_psse:
        psspy.psseinit(sd.PSSE_BUSES)

    needs_rx = [f"{sp['tag']}_V{sp['v_poi']:.2f}" for sp in selected if sp["pf"] < UPF_PF]
    if needs_rx and grid_to_bus is None and grid_rx_pu is None:
        # CTUIL MODIFICATION 2026-10-14: a warning only (the estimate was always optional in the V loop too);
        # without R, X the case runs with one fixed E per pass, exactly as before.
        print(f"[WARNING] -- grid_to_bus / grid_rx_pu not given: for {', '.join(needs_rx)} E cannot be estimated, so it "
              f"stays fixed during the P and Q stages (may not converge for deep lead / lag). Give grid_to_bus "
              f"(and grid_circuit_id) or grid_rx_pu=(R, X) to let E follow the dispatch.")
    _check_base_case(base_sav, grid_bus)
    results = list(kept)
    start_dir = os.getcwd()
    os.chdir(out_dir)             # set_dispatch.run_case saves <name>.sav and <name>_report.csv in the working folder
    try:
        for spec in selected:
            name = f"{spec['tag']}_V{spec['v_poi']:.2f}"
            track = {}                                # last values of this case, filled by _run_one_case
            try:
                results.append(_run_one_case(spec, base_sav, out_dir, work_root, s, track))
            except Exception as exc:                  # CTUIL MODIFICATION 2026-10-14: no failure stops the batch
                # classify: what kind of "not accepted" is it?
                if isinstance(exc, CaseFailed):
                    status = exc.status
                elif isinstance(exc, sd.InfeasibleTargetError):
                    status = "NOT_ACHIEVABLE"         # extreme-limit state is at the required voltage
                elif isinstance(exc, RuntimeError):
                    status = "NOT_CONVERGED"          # a load flow did not converge
                else:
                    status = "ERROR"                  # unexpected (bad input, PSS/E call refused, ...)
                reason = f"{type(exc).__name__}: {exc}"
                # an unaccepted case must leave NO normal .sav behind (run_case saves one in every pass)
                for stale in [f for f in os.listdir(out_dir) if f.startswith(name + "_") and f.endswith((".sav", "_report.csv"))
                              and "_INFEASIBLE" not in f and not f.endswith(tuple(f"_{x}.sav" for x in STATUS_SUFFIXES))]:
                    try:
                        os.remove(os.path.join(out_dir, stale))
                    except OSError:
                        pass
                saved = _save_unaccepted_case(out_dir, track, status, reason)
                print(f"[ERROR] -- {name} {status}: {reason}")
                if saved:
                    print(f"[INFO] -- saved for inspection: {saved}")
                nan = float("nan")
                results.append(dict(name=track.get("final_name", name), tag=spec["tag"], sav_file=saved, status=status, reason=reason,
                                    passes=track.get("n", 0), attempts=len(track.get("attempts", [])), p_poi=track.get("p", nan), q_poi=track.get("q", nan),
                                    v_poi=track.get("v", nan), e_thevenin=track.get("e", nan),
                                    p_target=track.get("p_target", nan), q_target=track.get("q_target", nan),
                                    v_target=track.get("v_target", nan)))
                if stop_on_error:
                    raise
    finally:
        os.chdir(start_dir)
        if results:
            _write_summary(out_dir, results, [sp["tag"] for sp in (cases or SEVEN_CASES)])
    ok = sum(1 for r in results if r["status"] == "OK")
    print(f"\n[RESULT] -- {ok} of {len(results)} case(s) accepted and saved in {out_dir}; summary: {SUMMARY_CSV}")
    for r in results:                                 # which exact cases need improvement
        if r["status"] != "OK":
            print(f"[RESULT] --   {r['name']}: {r['status']} -- {r.get('reason', '')}")
    return results


# ------------------------------------------------------------------------------ run directly
# Edit these, then run the file. None = must be filled in.
USER_SETTINGS = dict(
    sav_in=None,            # r"C:\...\base_flat.sav"  (flat, pre-dispatch, grid impedance included)
    poi_bus=None,           # PoI bus
    poi_meas_bus=None,      # bus at the plant end of the measurement line
    grid_bus=None,          # slack / grid generator bus
    cq_mw=None,             # connectivity quantum, MW
    output_dir="seven_cases",
    # optional: v_bus=..., grid_to_bus=..., circuit_id="1", p_tolerance=0.5, v_tolerance=0.002 ...
)

if __name__ == "__main__":
    missing = [k for k in ("sav_in", "poi_bus", "poi_meas_bus", "grid_bus", "cq_mw") if USER_SETTINGS.get(k) is None]
    if missing:
        raise SystemExit(f"Edit USER_SETTINGS at the bottom of this file first: {', '.join(missing)} not set.")
    prepare_seven_cases(**USER_SETTINGS)
