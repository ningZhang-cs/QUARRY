const CASES = {
  max_deg: {
    id: "max_deg",
    title: "Wigderson100 · max_deg_remove_node (Figure 1)",
    subtitle: "coq-wigderson/coloring.v · Kernel-checked proof with 0 Admitted",
    benchBadge: "Graph Verification (Coq 8.13)",
    treeBadge: "Depth 3 · 12 nodes",
    leafBadge: "6 automated leaves",
    goalDesc: "Removing a vertex x non-adjacent to a maximum-degree vertex v preserves max_deg across four interacting graph definitions (degree, max_deg, remove_node, adj).",
    goalLines: [
      { t: "ctx", s: "  Lemma max_deg_remove_node :" },
      { t: "ctx", s: "    forall (n : nat) (g : graph) (v x : node)," },
      { t: "ctx", s: "      degree v g = Some n -> degree x g = Some n ->" },
      { t: "ctx", s: "      max_deg g = n -> ~ S.In x (adj g v) -> x <> v ->" },
      { t: "ctx", s: "      max_deg (remove_node x g) = n." }
    ],
    leftHeading: "Planned root decomposition (4 sublemmas)",
    leftNote: "Ranked top-1 among 7 valid candidates. Splits equality via Nat.le_antisymm and introduces four targeted helper lemmas verified under Admitted before recursing.",
    leftLines: [
      { t: "meta", s: "  (* Top-ranked root decomposition *)"},
      { t: "ctx", s: "  [LEMMA] aux_max_deg_remove_node_le :" },
      { t: "ctx", s: "    forall g x, (max_deg (remove_node x g) <= max_deg g)%nat." },
      { t: "ctx", s: "  [LEMMA] aux_adj_remove_node_neq :" },
      { t: "ctx", s: "    forall g v x, v <> x -> S.Equal (adj (remove_node x g) v) (S.remove x (adj g v))." },
      { t: "ctx", s: "  [LEMMA] aux_degree_remove_node_preserve :" },
      { t: "ctx", s: "    forall g v x, S.Equal ... -> ~ S.In x (adj g v) ->" },
      { t: "ctx", s: "      S.cardinal (adj (remove_node x g) v) = S.cardinal (adj g v)." },
      { t: "ctx", s: "  [LEMMA] aux_max_deg_ge_degree :" },
      { t: "ctx", s: "    forall g v n, degree v g = Some n -> (max_deg g < n)%nat -> False." },
      { t: "meta", s: "  (* Root target script closing max_deg_remove_node *)"},
      { t: "ctx", s: "  Proof." },
      { t: "ctx", s: "    intros n g v x Hv Hx Hmax Hnot_adj Hneq." },
      { t: "ctx", s: "    apply Nat.le_antisymm." },
      { t: "ctx", s: "    - rewrite <- Hmax. apply aux_max_deg_remove_node_le." },
      { t: "ctx", s: "    - destruct (Nat.le_gt_cases n (max_deg (remove_node x g))) as [Hle|Hlt]." },
      { t: "ctx", s: "      + exact Hle." },
      { t: "ctx", s: "      + exfalso. apply (aux_max_deg_ge_degree (remove_node x g) v n)." },
      { t: "ctx", s: "        * (* via aux_adj_remove_node_neq & aux_degree_remove_node_preserve *)" },
      { t: "ctx", s: "        * exact Hlt." },
      { t: "ctx", s: "  Qed." }
    ],
    rightHeading: "Discharged leaf proofs (CoqHammer)",
    rightNote: "Once decomposed so each leaf involves only one or two definitions, CoqHammer reconstructs standalone kernel-checked tactics (srun, sfirstorder, sauto).",
    rightLines: [
      { t: "meta", s: "  (* Depth-1 leaf: closed directly by CoqHammer *)"},
      { t: "ctx", s: "  Lemma aux_max_deg_remove_node_le : ..." },
      { t: "add", s: "+ Proof. srun (eauto) use: remove_node_subgraph, max_deg_subgraph" },
      { t: "add", s: "+   unfold: remove_node. Qed." },
      { t: "meta", s: "  (* Depth-2 leaf: set cardinality preservation *)"},
      { t: "ctx", s: "  Lemma aux_remove_notin_equal : forall x s, ~ S.In x s -> S.Equal (S.remove x s) s." },
      { t: "add", s: "+ Proof. srun (eauto) use: SP.remove_equal unfold: node, nodeset. Qed." },
      { t: "meta", s: "  (* Depth-3 leaves: map lookup & list maximum *)"},
      { t: "ctx", s: "  Lemma aux_find_remove_neq : forall A k x m, k <> x -> M.find k (M.remove x m) = M.find k m." },
      { t: "add", s: "+ Proof. srun (eauto) use: WP.F.remove_neq_o. Qed." },
      { t: "ctx", s: "  Lemma aux_list_max_ge_in_nat : ..." },
      { t: "add", s: "+ Proof. sfirstorder. Qed." },
      { t: "ctx", s: "  Lemma aux_InA_In_elements : ..." },
      { t: "add", s: "+ Proof. sauto q: on. Qed." }
    ]
  },

  pytha: {
    id: "pytha",
    title: "CoqGym100 · fermat4::pytha_thm2",
    subtitle: "CoqGym/fermat4/Pythagorean.v · Kernel-checked proof with 0 Admitted",
    benchBadge: "Number Theory (Coq 8.11)",
    treeBadge: "Depth 2 · 5 nodes",
    leafBadge: "2 Hammer leaves + lia/ring",
    goalDesc: "Every triple in the parametric Pythagorean family pytha_set satisfies the full positivity and algebraic predicate is_pytha.",
    goalLines: [
      { t: "ctx", s: "  Lemma pytha_thm2 : forall a b c : Z, (pytha_set a b c) -> (is_pytha a b c)." }
    ],
    leftHeading: "Depth-2 decomposition (4 sublemmas)",
    leftNote: "Isolates positivity reasoning into aux_pytha_pos, then recursively splits it into bounds on (p, q) and two non-negativity inequalities.",
    leftLines: [
      { t: "ctx", s: "  Lemma pytha_thm2 : forall a b c : Z, pytha_set a b c -> is_pytha a b c." },
      { t: "ctx", s: "  Proof." },
      { t: "ctx", s: "    intros a b c H. unfold pytha_set in H." },
      { t: "ctx", s: "    destruct H as [p [q [m [Hab [Hc [Hm Hpq]]]]]]." },
      { t: "ctx", s: "    unfold is_pytha. split." },
      { t: "ctx", s: "    - exact (aux_pytha_pos a b c p q m Hab Hc Hm Hpq)." },
      { t: "ctx", s: "    - destruct Hab as [[Ha Hb] | [Ha Hb]]; subst a b c; ring." },
      { t: "ctx", s: "  Qed." },
      { t: "meta", s: "  (* Depth-1 node delegates inequalities to leaves *)"},
      { t: "ctx", s: "  Lemma aux_pytha_pos : ... -> pos_triple a b c." },
      { t: "ctx", s: "  Proof." },
      { t: "ctx", s: "    intros a b c p q m H Hc Hm Hpq." },
      { t: "ctx", s: "    destruct (aux_cond_pq_bounds p q Hpq) as [Hp Hpq_le]." },
      { t: "ctx", s: "    assert (Hsub : 0 <= q * q - p * p) by (apply aux_sq_sub_nonneg; assumption)." },
      { t: "ctx", s: "    assert (Hsum : 0 <= p * p + q * q) by (apply aux_sum_sq_nonneg)." },
      { t: "ctx", s: "    (* combine non-negativity via Z.mul_nonneg_nonneg & lia *)" },
      { t: "ctx", s: "  Qed." }
    ],
    rightHeading: "Discharged leaf proofs",
    rightNote: "CoqHammer retrieves project lemmas sqr_sub1 and sqr_sum2 automatically to close both algebraic leaf obligations in one step.",
    rightLines: [
      { t: "meta", s: "  (* Depth-2 leaves closed by CoqHammer *)"},
      { t: "ctx", s: "  Lemma aux_sq_sub_nonneg :" },
      { t: "ctx", s: "    forall p q : Z, 0 <= p -> p <= q -> 0 <= q * q - p * p." },
      { t: "add", s: "+ Proof. srun (eauto) use: sqr_sub1. Qed." },
      { t: "ctx", s: "  Lemma aux_sum_sq_nonneg :" },
      { t: "ctx", s: "    forall p q : Z, 0 <= p * p + q * q." },
      { t: "add", s: "+ Proof. srun (eauto) use: sqr_sum2. Qed." },
      { t: "meta", s: "  (* Depth-2 leaf closed by tactic automation *)"},
      { t: "ctx", s: "  Lemma aux_cond_pq_bounds : forall p q : Z, cond_pq p q -> 0 <= p /\\ p <= q." },
      { t: "add", s: "+ Proof. intros p q H. unfold cond_pq, cond_pqb in H." },
      { t: "add", s: "+   repeat match goal with H0 : _ /\\ _ |- _ => destruct H0 end. lia. Qed." }
    ]
  },

  two_sum: {
    id: "two_sum",
    title: "TransBench58 · two_sum_correct",
    subtitle: "transbench/task_010.v · Rust/Verus-to-Rocq verified specification",
    benchBadge: "Translated Verus Spec (Rocq 8.20)",
    treeBadge: "Depth 1 · 3 nodes",
    leafBadge: "2 custom spec lemmas",
    goalDesc: "Out-of-distribution translated specification: proves that searching all index pairs (i < j < len) returns a valid witness pair summing to target.",
    goalLines: [
      { t: "ctx", s: "  Theorem two_sum_correct : forall (nums : list Z) (target : Z)," },
      { t: "ctx", s: "    two_sum_requires nums target ->" },
      { t: "ctx", s: "    two_sum_spec nums target (two_sum nums target)." }
    ],
    leftHeading: "Custom helper-lemma decomposition",
    leftNote: "Introduces two reusable lemmas characterizing all_pairs membership and List.find soundness—lemmas that built-in goal splitting cannot generate.",
    leftLines: [
      { t: "ctx", s: "  Theorem two_sum_correct : ..." },
      { t: "ctx", s: "  Proof." },
      { t: "ctx", s: "    intros nums target [i [j [Hij [Hj Hsum]]]]." },
      { t: "ctx", s: "    unfold two_sum, two_sum_spec." },
      { t: "ctx", s: "    assert (Hin : In (i, j) (all_pairs (length nums)))" },
      { t: "ctx", s: "      by (apply aux_all_pairs_in; split; assumption)." },
      { t: "ctx", s: "    assert (Hgood : pair_good nums target (i, j) = true)" },
      { t: "ctx", s: "      by (unfold pair_good; simpl; apply Z.eqb_eq; exact Hsum)." },
      { t: "ctx", s: "    destruct (aux_find_some _ (pair_good nums target) _ (i, j) Hin Hgood)" },
      { t: "ctx", s: "      as [[a b] [Hfind [Hin' Hgood']]]." },
      { t: "ctx", s: "    destruct (proj1 (aux_all_pairs_in (length nums) a b) Hin') as [Hab Hb]." },
      { t: "ctx", s: "    unfold pair_good in Hgood'; simpl in Hgood'; apply Z.eqb_eq in Hgood'." },
      { t: "ctx", s: "    exists a, b. repeat split; assumption." },
      { t: "ctx", s: "  Qed." }
    ],
    rightHeading: "Discharged sublemma proofs",
    rightNote: "Each sublemma isolates a single list-library equivalence and discharges cleanly without unfolding the full program specification.",
    rightLines: [
      { t: "ctx", s: "  Lemma aux_all_pairs_in : forall n i j : nat," },
      { t: "ctx", s: "    In (i, j) (all_pairs n) <-> (i < j)%nat /\\ (j < n)%nat." },
      { t: "add", s: "+ Proof. intros n i j. unfold all_pairs. rewrite in_flat_map. split." },
      { t: "add", s: "+   - intros [i' [Hi' Hmap]]. rewrite in_map_iff in Hmap." },
      { t: "add", s: "+     destruct Hmap as [j' [Heq Hj']]. inversion Heq; subst." },
      { t: "add", s: "+     rewrite in_seq in Hi', Hj'. lia." },
      { t: "add", s: "+   - intros [Hij Hjn]. exists i. rewrite in_seq. split; [lia|]." },
      { t: "add", s: "+     rewrite in_map_iff. exists j; split; [reflexivity | rewrite in_seq; lia]. Qed." },
      { t: "ctx", s: "  Lemma aux_find_some : forall A (f : A -> bool) l x," },
      { t: "ctx", s: "    In x l -> f x = true -> exists y, find f l = Some y /\\ In y l /\\ f y = true." },
      { t: "add", s: "+ Proof. intros A f l x HIn Hfx. destruct (find f l) as [y|] eqn:Hfind." },
      { t: "add", s: "+   - exists y; split; [reflexivity | exact (@find_some A f l y Hfind)]." },
      { t: "add", s: "+   - exfalso. pose proof (@find_none A f l Hfind x HIn) as Hfalse." },
      { t: "add", s: "+     rewrite Hfx in Hfalse; discriminate. Qed." }
    ]
  }
};

const FALLBACK_DATA = {
  rq1: {
    all: {
      label: "All Benchmarks (n = 258)",
      takeaway: "Across all 258 theorems under a uniform 10-minute budget (GPT-5.2), QUARRY solves 116 theorems (45.0%), outperforming the strongest baseline PALM (34.5%) by +10.5 percentage points and Cobblestone (28.7%) by +16.3 percentage points. Replacing CoqHammer with Cobblestone as the leaf solver further reaches 126 / 258 (48.8%).",
      rows: [
        { key: "quarry", method: "QUARRY (ours)", category: "Planning + Hammer", rate: 45.0, solved: "116 / 258", av: null, highlight: true },
        { key: "palm", method: "PALM", category: "Retrieval + LLM", rate: 34.5, solved: "89 / 258", av: 40.4 },
        { key: "cot", method: "ChainOfThought", category: "One-shot LLM", rate: 29.8, solved: "77 / 258", av: 59.7 },
        { key: "cobblestone", method: "Cobblestone", category: "LLM Proof Repair", rate: 28.7, solved: "74 / 258", av: 78.4 },
        { key: "coqhammer", method: "CoqHammer", category: "ATP / Hammer", rate: 15.9, solved: "41 / 258", av: 182.9 },
        { key: "proverbot", method: "Proverbot9001", category: "Neural Tactic Search", rate: 8.9, solved: "23 / 258", av: 404.3 }
      ]
    },
    coqgym: {
      label: "CoqGym100 (n = 100)",
      takeaway: "On CoqGym100, QUARRY proves 55 / 100 theorems (55.0%), improving by +7 pp over PALM (48%) and +17 pp over Cobblestone (38%), while using 7.2 LLM requests per theorem vs. Cobblestone's 11.5. Using Cobblestone as QUARRY's leaf solver proves 62 / 100 (+7).",
      rows: [
        { key: "quarry", method: "QUARRY (ours)", category: "Planning + Hammer", rate: 55.0, solved: "55 / 100", av: null, highlight: true },
        { key: "palm", method: "PALM", category: "Retrieval + LLM", rate: 48.0, solved: "48 / 100", av: 27.1 },
        { key: "cot", method: "ChainOfThought", category: "One-shot LLM", rate: 45.0, solved: "45 / 100", av: 37.8 },
        { key: "cobblestone", method: "Cobblestone", category: "LLM Proof Repair", rate: 38.0, solved: "38 / 100", av: 78.9 },
        { key: "coqhammer", method: "CoqHammer", category: "ATP / Hammer", rate: 19.0, solved: "19 / 100", av: 189.5 },
        { key: "proverbot", method: "Proverbot9001", category: "Neural Tactic Search", rate: 13.0, solved: "13 / 100", av: 323.1 }
      ]
    },
    wigderson: {
      label: "Wigderson100 (n = 100)",
      takeaway: "On Wigderson100 (graph-coloring software verification), QUARRY proves 52 / 100 theorems (52.0%), outperforming PALM (39%) by +13 pp and Cobblestone (35%) by +17 pp. Using Cobblestone as QUARRY's leaf solver proves 55 / 100 (+3).",
      rows: [
        { key: "quarry", method: "QUARRY (ours)", category: "Planning + Hammer", rate: 52.0, solved: "52 / 100", av: null, highlight: true },
        { key: "palm", method: "PALM", category: "Retrieval + LLM", rate: 39.0, solved: "39 / 100", av: 41.0 },
        { key: "cobblestone", method: "Cobblestone", category: "LLM Proof Repair", rate: 35.0, solved: "35 / 100", av: 57.1 },
        { key: "cot", method: "ChainOfThought", category: "One-shot LLM", rate: 31.0, solved: "31 / 100", av: 67.7 },
        { key: "coqhammer", method: "CoqHammer", category: "ATP / Hammer", rate: 22.0, solved: "22 / 100", av: 136.4 },
        { key: "tactician", method: "Tactician", category: "Online Tactic Learner", rate: 13.0, solved: "13 / 100", av: 300.0 },
        { key: "proverbot", method: "Proverbot9001", category: "Neural Tactic Search", rate: 10.0, solved: "10 / 100", av: 420.0 }
      ]
    },
    transbench: {
      label: "TransBench58 (n = 58)",
      takeaway: "On TransBench58 (out-of-distribution Rust/Verus-to-Rocq specifications), non-LLM baselines prove 0 theorems and LLM baselines reach 2-3%. QUARRY proves 9 / 58 (15.5%, rounded to 16% in Table 2), a +13 pp margin over the strongest baseline.",
      rows: [
        { key: "quarry", method: "QUARRY (ours)", category: "Planning + Hammer", rate: 15.5, solved: "9 / 58", av: null, highlight: true },
        { key: "palm", method: "PALM", category: "Retrieval + LLM", rate: 3.4, solved: "2 / 58", av: 350.0 },
        { key: "cot", method: "ChainOfThought", category: "One-shot LLM", rate: 1.7, solved: "1 / 58", av: 800.0 },
        { key: "cobblestone", method: "Cobblestone", category: "LLM Proof Repair", rate: 1.7, solved: "1 / 58", av: 800.0 },
        { key: "rango", method: "Rango", category: "Retrieval + Repair", rate: 1.7, solved: "1 / 58", av: 800.0 },
        { key: "coqhammer", method: "CoqHammer", category: "ATP / Hammer", rate: 0.0, solved: "0 / 58", av: "inf" },
        { key: "tactician", method: "Tactician", category: "Online Tactic Learner", rate: 0.0, solved: "0 / 58", av: "inf" },
        { key: "proverbot", method: "Proverbot9001", category: "Neural Tactic Search", rate: 0.0, solved: "0 / 58", av: "inf" }
      ]
    }
  },
  ablations: {
    components: [
      { group: "Ranking ablation", config: "QUARRY-NoRank (unranked)", coqgym: 51, wigderson: 49, transbench: 12 },
      { group: "Ranking ablation", config: "QUARRY (with difficulty ranking)", coqgym: 55, wigderson: 52, transbench: 16, highlight: true },
      { group: "Hammer integration", config: "CoqHammer only", coqgym: 19, wigderson: 22, transbench: 0 },
      { group: "Hammer integration", config: "QUARRY-NoHammer", coqgym: 41, wigderson: 23, transbench: 9 },
      { group: "Hammer integration", config: "QUARRY-NoHammer U CoqHammer", coqgym: 49, wigderson: 40, transbench: 9 },
      { group: "Hammer integration", config: "QUARRY (hammer at every node)", coqgym: 55, wigderson: 52, transbench: 16, highlight: true }
    ],
    ranking: [
      { group: "Feature set", config: "Statement only (9 features)", coqgym: 49, wigderson: 51, transbench: 9 },
      { group: "Feature set", config: "Intros-state only (19 features)", coqgym: 54, wigderson: 50, transbench: 14 },
      { group: "Feature set", config: "Full feature set (28 features, default)", coqgym: 55, wigderson: 52, transbench: 16, highlight: true },
      { group: "Aggregation", config: "mean", coqgym: 50, wigderson: 49, transbench: 10 },
      { group: "Aggregation", config: "sum", coqgym: 53, wigderson: 51, transbench: 14 },
      { group: "Aggregation", config: "max (bottleneck, default)", coqgym: 55, wigderson: 52, transbench: 16, highlight: true }
    ]
  }
};

function escapeHtml(str) {
  return String(str).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function renderLines(lines) {
  return lines
    .map((ln) => {
      const marker = ln.s.charAt(0).trim();
      const rest = ln.s.slice(2);
      const code = rest.trimStart();
      const indent = rest.length - code.length;
      return (
        `<span class="diff-line ${ln.t}" style="--indent:${indent}">` +
        `<span class="diff-mark">${marker}</span>` +
        `<span class="diff-code">${escapeHtml(code)}</span></span>`
      );
    })
    .join("");
}

function selectTab(buttons, isSelected) {
  buttons.forEach((btn) => {
    const on = isSelected(btn);
    btn.classList.toggle("active", on);
    btn.setAttribute("aria-selected", on ? "true" : "false");
    btn.tabIndex = on ? 0 : -1;
  });
}

function enableTabKeys(tablist) {
  tablist.addEventListener("keydown", (e) => {
    const tabs = Array.from(tablist.querySelectorAll('[role="tab"]'));
    const i = tabs.indexOf(document.activeElement);
    if (i < 0) return;
    let next = null;
    if (e.key === "ArrowRight" || e.key === "ArrowDown") next = tabs[(i + 1) % tabs.length];
    else if (e.key === "ArrowLeft" || e.key === "ArrowUp") next = tabs[(i - 1 + tabs.length) % tabs.length];
    else if (e.key === "Home") next = tabs[0];
    else if (e.key === "End") next = tabs[tabs.length - 1];
    if (!next) return;
    e.preventDefault();
    next.focus();
    next.click();
  });
}

function renderCase(caseId) {
  const c = CASES[caseId];
  if (!c) return;
  document.getElementById("case-title").textContent = c.title;
  document.getElementById("case-subtitle").textContent = c.subtitle;
  document.getElementById("case-bench-badge").textContent = c.benchBadge;
  document.getElementById("case-tree-badge").textContent = c.treeBadge;
  document.getElementById("case-leaf-badge").textContent = c.leafBadge;
  document.getElementById("case-goal-desc").textContent = c.goalDesc;
  document.getElementById("case-goal-code").innerHTML = renderLines(c.goalLines);

  document.getElementById("case-left-heading").textContent = c.leftHeading;
  document.getElementById("case-left-note").textContent = c.leftNote;
  document.getElementById("case-left-code").innerHTML = renderLines(c.leftLines);

  document.getElementById("case-right-heading").textContent = c.rightHeading;
  document.getElementById("case-right-note").textContent = c.rightNote;
  document.getElementById("case-right-code").innerHTML = renderLines(c.rightLines);

  selectTab(document.querySelectorAll("[data-case]"), (btn) => btn.dataset.case === caseId);
  document.getElementById("case-panel").setAttribute("aria-labelledby", `case-tab-${caseId}`);
}

let benchData = FALLBACK_DATA;
const lbState = { bench: "all", sortDir: "desc" };

function renderLeaderboard() {
  const block = benchData.rq1[lbState.bench];
  if (!block) return;
  const rows = block.rows.slice().sort((a, b) =>
    lbState.sortDir === "desc" ? b.rate - a.rate : a.rate - b.rate
  );
  const maxRate = Math.max(...rows.map((r) => r.rate), 1);

  const th = document.querySelector("#lb-table th.sortable");
  if (th) {
    th.setAttribute("aria-sort", lbState.sortDir === "desc" ? "descending" : "ascending");
    const arrow = th.querySelector(".sort-arrow");
    if (arrow) arrow.textContent = lbState.sortDir === "desc" ? "▼" : "▲";
  }

  document.getElementById("lb-body").innerHTML = rows
    .map((r) => {
      const width = ((r.rate / maxRate) * 100).toFixed(1);
      const avText = r.av === null ? "—" : r.av === "inf" ? "∞" : `${Number(r.av).toFixed(1)}%`;
      return `
        <tr class="${r.highlight ? "row-ours" : ""}">
          <td>${escapeHtml(r.method)}</td>
          <td class="col-family">${escapeHtml(r.category)}</td>
          <td class="num"><span class="mono-strong">${r.rate.toFixed(1)}%</span></td>
          <td class="bar-cell col-bar" aria-hidden="true">
            <div class="bar-track"><div class="bar-fill ${r.highlight ? "ours" : ""}" style="width:${width}%"></div></div>
          </td>
          <td class="num">${escapeHtml(r.solved)}</td>
          <td class="num">${avText}</td>
        </tr>`;
    })
    .join("");

  document.getElementById("lb-foot").innerHTML =
    `<span>Benchmark: <span class="mono-strong">${escapeHtml(block.label)}</span> · Controlled backend: <span class="mono-strong">GPT-5.2</span></span>` +
    `<span>Budget: 10 min wall-clock · 60 LLM requests · 30 s CoqHammer timeout</span>`;

  document.getElementById("lb-takeaway").textContent = block.takeaway;
}

function renderAblationTable(tbodyId, items) {
  let html = "";
  let lastGroup = null;
  items.forEach((item) => {
    if (item.group !== lastGroup) {
      html += `<tr class="row-group"><td colspan="4">${escapeHtml(item.group)}</td></tr>`;
      lastGroup = item.group;
    }
    html += `
      <tr class="${item.highlight ? "row-ours" : ""}">
        <td>${escapeHtml(item.config)}</td>
        <td class="num">${item.coqgym}%</td>
        <td class="num">${item.wigderson}%</td>
        <td class="num">${item.transbench}%</td>
      </tr>`;
  });
  document.getElementById(tbodyId).innerHTML = html;
}

document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll("[data-case]").forEach((btn) => {
    btn.addEventListener("click", () => renderCase(btn.dataset.case));
  });
  renderCase("max_deg");

  document.querySelectorAll("[data-result-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.resultTab;
      selectTab(document.querySelectorAll("[data-result-tab]"), (b) => b.dataset.resultTab === target);
      document.querySelectorAll("[data-result-panel]").forEach((p) =>
        p.classList.toggle("active", p.dataset.resultPanel === target)
      );
    });
  });

  document.querySelectorAll('[role="tablist"]').forEach(enableTabKeys);

  document.querySelectorAll("[data-rq1-bench]").forEach((btn) => {
    btn.addEventListener("click", () => {
      lbState.bench = btn.dataset.rq1Bench;
      document.querySelectorAll("[data-rq1-bench]").forEach((b) => {
        const on = b.dataset.rq1Bench === lbState.bench;
        b.classList.toggle("active", on);
        b.setAttribute("aria-pressed", on ? "true" : "false");
      });
      renderLeaderboard();
    });
  });

  const sortBtn = document.querySelector("#lb-table th.sortable .th-sort");
  if (sortBtn) {
    sortBtn.addEventListener("click", () => {
      lbState.sortDir = lbState.sortDir === "desc" ? "asc" : "desc";
      renderLeaderboard();
    });
  }

  renderLeaderboard();
  renderAblationTable("ablation-comp-body", benchData.ablations.components);
  renderAblationTable("ablation-rank-body", benchData.ablations.ranking);

  fetch("assets/benchmarks-data.json")
    .then((res) => (res.ok ? res.json() : null))
    .then((data) => {
      if (!data) return;
      benchData = data;
      renderLeaderboard();
      renderAblationTable("ablation-comp-body", benchData.ablations.components);
      renderAblationTable("ablation-rank-body", benchData.ablations.ranking);
    })
    .catch(() => {});

  const lightbox = document.getElementById("lightbox");
  const lbImg = document.getElementById("lightbox-img");
  const lbCap = document.getElementById("lightbox-cap");
  const lbClose = document.getElementById("lightbox-close");
  let lbOpener = null;

  document.querySelectorAll(".fig-stage").forEach((stage) => {
    stage.addEventListener("click", () => {
      const img = stage.querySelector("img");
      const cap = stage.parentElement.querySelector(".fig-caption");
      if (!img) return;
      lbImg.src = img.src;
      lbImg.alt = img.alt;
      lbCap.textContent = cap ? cap.textContent.trim().replace(/\s+/g, " ") : img.alt;
      lbOpener = stage;
      lightbox.hidden = false;
      document.body.classList.add("no-scroll");
      lbClose.focus();
    });
  });

  const closeLb = () => {
    if (lightbox.hidden) return;
    lightbox.hidden = true;
    document.body.classList.remove("no-scroll");
    if (lbOpener) lbOpener.focus();
    lbOpener = null;
  };
  lbClose.addEventListener("click", closeLb);
  lightbox.addEventListener("click", (e) => {
    if (e.target === lightbox) closeLb();
  });
  document.addEventListener("keydown", (e) => {
    if (lightbox.hidden) return;
    if (e.key === "Escape") closeLb();
    if (e.key === "Tab") {
      e.preventDefault();
      lbClose.focus();
    }
  });

  document.querySelectorAll("[data-copy-target]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const el = document.getElementById(btn.dataset.copyTarget);
      if (!el) return;
      const text = el.textContent.trim();
      const orig = btn.textContent;
      try {
        await navigator.clipboard.writeText(text);
        btn.textContent = "Copied!";
      } catch {
        const ta = document.createElement("textarea");
        ta.value = text;
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        document.body.removeChild(ta);
        btn.textContent = "Copied!";
      }
      setTimeout(() => {
        btn.textContent = orig;
      }, 1600);
    });
  });
});
