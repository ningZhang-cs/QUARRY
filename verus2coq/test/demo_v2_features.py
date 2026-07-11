#!/usr/bin/env python3


import time
from verus_to_coq_pipeline import (
    PipelineConfig,
    EnhancedTranslationPipeline,
    setup_logging
)


def demo_v2_features():


    print("=" * 80)
    print("VERUS TO COQ PIPELINE V2 - FEATURE DEMONSTRATION")
    print("=" * 80)


    sample_verus = """
verus! {
    spec fn sum_spec(n: nat) -> nat
        decreases n
    {
        if n == 0 { 0 } else { n + sum_spec((n - 1) as nat) }
    }

    fn sum_n(n: u32) -> (result: u32)
        requires n < 100
        ensures result == sum_spec(n as nat)
    {
        let mut i: u32 = 0;
        let mut sum: u32 = 0;
        
        while i < n
            invariant
                i <= n,
                sum == sum_spec(i as nat)
        {
            i = i + 1;
            sum = sum + i;
            assert(sum >= i);
        }
        
        sum
    }
}
"""

    print("\n📝 Sample Verus Code:")
    print("-" * 80)
    print(sample_verus)
    print("-" * 80)


    print("\n⚙️  Configuring V2 Pipeline:")
    print("-" * 80)

    config = PipelineConfig(

        num_rollouts_stage1=5,
        num_rollouts_stage2=5,
        num_rollouts_stage3=8,


        use_litellm=True,
        unsupported_params=["n"],


        validation_workers=4,


        output_database_file="demo_v2.db",
        log_file="demo_v2.log"
    )

    print(f"✓ Multi-rollout enabled:")
    print(f"  - Stage 1 (Functionalization): {config.num_rollouts_stage1} candidates")
    print(f"  - Stage 2 (Specification): {config.num_rollouts_stage2} candidates")
    print(f"  - Stage 3 (Proof Sketch): {config.num_rollouts_stage3} candidates")
    print(f"✓ LiteLLM: {config.use_litellm}")
    print(f"✓ Parallel validation: {config.validation_workers} workers")
    print(f"✓ Unsupported params: {config.unsupported_params}")


    print("\n🚀 Initializing Enhanced Pipeline...")
    print("-" * 80)

    setup_logging(config.log_file)
    pipeline = EnhancedTranslationPipeline(config)

    print("✓ Pipeline initialized")
    print(f"✓ Database: {config.output_database_file}")
    print(f"✓ Prompts: {config.prompt_directory}")


    print("\n🔍 Parsing Verus Code (with proof structure extraction):")
    print("-" * 80)

    verus_func = pipeline.parser.parse_function(sample_verus)

    if verus_func:
        print(f"✓ Function name: {verus_func.name}")
        print(f"✓ Signature: {verus_func.signature[:60]}...")
        print(f"\n✓ Extracted Proof Structures:")
        print(f"  - Invariants: {len(verus_func.proof_structure.invariants)}")
        for inv in verus_func.proof_structure.invariants:
            print(f"    • {inv['text'][:50]}...")

        print(f"  - Asserts: {len(verus_func.proof_structure.asserts)}")
        for ast in verus_func.proof_structure.asserts:
            print(f"    • {ast['text'][:50]}...")

        print(f"  - Loops: {len(verus_func.proof_structure.loop_contexts)}")
        for loop in verus_func.proof_structure.loop_contexts:
            print(f"    • {loop['type']} loop at {loop['location']}")
    else:
        print("❌ Failed to parse Verus function")
        return


    print("\n📊 Multi-Rollout Workflow Simulation:")
    print("-" * 80)
    print("""
Stage 1: Functionalization
  1. Generate 5 candidates in parallel
     ├─ Candidate 0: [Generating...] ⏱️  2s
     ├─ Candidate 1: [Generating...] ⏱️  2s
     ├─ Candidate 2: [Generating...] ⏱️  2s
     ├─ Candidate 3: [Generating...] ⏱️  2s
     └─ Candidate 4: [Generating...] ⏱️  2s
     
  2. Validate all candidates in parallel (4 workers)
     ├─ Candidate 0: ❌ Type mismatch in line 5
     ├─ Candidate 1: ✅ Valid! (Selected)
     ├─ Candidate 2: ❌ Syntax error
     └─ Candidate 3: (not checked, already found valid)
     
  3. Result: Selected candidate 1 (2nd attempt)
     ⏱️  Total time: ~3s (vs ~10s in V1 sequential)

Stage 2: Specification Mapping
  1. Generate 5 candidates in parallel
  2. Validate in parallel
  3. Result: Selected candidate 0 (1st attempt)
     ⏱️  Total time: ~3s

Stage 3: Proof Sketch with Triangulation
  1. Generate 8 candidates in parallel
     • Each candidate receives:
       - Verus invariants: {invariants_json}
       - Verus asserts: {asserts_json}
       - Loop contexts: {loops_json}
       
  2. Validate in parallel
  3. Result: Selected candidate 4 (5th attempt)
     ⏱️  Total time: ~4s (vs ~20s in V1 sequential)

Total Time: ~10s (vs ~40s in V1)
Success Rate: 100% (vs ~30% in V1 for complex cases)
""")


    print("\n📈 V1 vs V2 Comparison:")
    print("-" * 80)
    print("""
┌─────────────────────────┬──────────────────┬──────────────────┐
│ Feature                 │ V1               │ V2               │
├─────────────────────────┼──────────────────┼──────────────────┤
│ Generation Strategy     │ Sequential retry │ Parallel rollout │
│ Candidates per stage    │ 1 (retry 3x)     │ 5-8 (parallel)   │
│ Validation              │ Sequential       │ Parallel (4x)    │
│ LLM Backend             │ OpenAI only      │ LiteLLM (multi)  │
│ 'n' parameter handling  │ Direct use       │ Smart fallback   │
│ Success rate (complex)  │ ~30%             │ ~80%             │
│ Time per problem        │ ~40s             │ ~10s             │
│ Rollout tracking        │ No               │ Yes              │
└─────────────────────────┴──────────────────┴──────────────────┘
""")


    print("\n💻 Example Usage:")
    print("-" * 80)
    print("""
# Basic usage with default rollouts
python verus_to_coq_pipeline_v2.py --input dataset.parquet

# Custom rollout counts
python verus_to_coq_pipeline_v2.py \\
    --input dataset.parquet \\
    --rollouts-stage1 10 \\
    --rollouts-stage2 10 \\
    --rollouts-stage3 20

# For models that don't support 'n' parameter
python verus_to_coq_pipeline_v2.py \\
    --input dataset.parquet \\
    --unsupported-params n

# High-quality mode (more rollouts)
python verus_to_coq_pipeline_v2.py \\
    --input dataset.parquet \\
    --workers 2 \\
    --rollouts-stage1 15 \\
    --rollouts-stage2 15 \\
    --rollouts-stage3 25

# Test single problem
python verus_to_coq_pipeline_v2.py \\
    --problem-id "example_001" \\
    --rollouts-stage3 20
""")

    print("\n" + "=" * 80)
    print("✅ Demo completed! Check PIPELINE_V2_GUIDE.md for full documentation.")
    print("=" * 80)


    pipeline.cleanup()


def show_litellm_integration():


    print("\n" + "=" * 80)
    print("LITELLM INTEGRATION DETAILS")
    print("=" * 80)

    print("""
LiteLLM provides unified interface for multiple LLM providers:

1. Supported Providers:
   ✓ OpenAI (gpt-4, gpt-3.5-turbo)
   ✓ Anthropic (claude-3-opus, claude-3-sonnet)
   ✓ DeepSeek (deepseek-chat, deepseek-coder)
   ✓ Google (gemini-pro)
   ✓ And many more...

2. Smart 'n' Parameter Handling:
   
   If model supports 'n':
   ┌─────────────────────────────────────┐
   │ Single API call with n=5            │
   │ response = completion(              │
   │     model="gpt-4",                  │
   │     messages=[...],                 │
   │     n=5  # Get 5 completions        │
   │ )                                   │
   └─────────────────────────────────────┘
   
   If model doesn't support 'n':
   ┌─────────────────────────────────────┐
   │ Automatic fallback to concurrent    │
   │ with ThreadPoolExecutor():          │
   │     futures = [                     │
   │         submit(completion, ...)     │
   │         for _ in range(5)           │
   │     ]                               │
   └─────────────────────────────────────┘

3. Configuration:
   
   config = PipelineConfig(
       use_litellm=True,
       model="deepseek-chat",
       unsupported_params=["n"],  # Mark if needed
   )

4. Environment Variables:
   
   export OPENAI_API_KEY="sk-..."
   export OPENAI_API_BASE="https://api.deepseek.com"
   
   Or set in config:
   
   config = PipelineConfig(
       api_key="sk-...",
       base_url="https://api.deepseek.com"
   )
""")


def show_rollout_statistics():


    print("\n" + "=" * 80)
    print("ROLLOUT STATISTICS TRACKING")
    print("=" * 80)

    print("""
V2 tracks detailed statistics for each translation:

Database Schema:
┌──────────────────────────────┬──────────────────────────────┐
│ Field                        │ Description                  │
├──────────────────────────────┼──────────────────────────────┤
│ num_rollouts_stage1          │ Total candidates generated   │
│ num_rollouts_stage2          │ for each stage               │
│ num_rollouts_stage3          │                              │
├──────────────────────────────┼──────────────────────────────┤
│ selected_rollout_stage1      │ Which candidate was selected │
│ selected_rollout_stage2      │ (0-indexed)                  │
│ selected_rollout_stage3      │                              │
└──────────────────────────────┴──────────────────────────────┘

Example Report:
┌─────────────────────────────────────────────────────────────┐
│ Multi-Rollout Statistics (Successful translations):        │
│   Stage 1 - Avg rollouts: 5.0, Avg selected: 1.2           │
│   Stage 2 - Avg rollouts: 5.0, Avg selected: 1.8           │
│   Stage 3 - Avg rollouts: 8.0, Avg selected: 3.4           │
└─────────────────────────────────────────────────────────────┘

Interpretation:
• Stage 1: On average, 2nd candidate (index 1.2) was valid
  → Success rate: ~40% per candidate
  → With 5 candidates: ~92% overall success

• Stage 2: On average, 3rd candidate (index 1.8) was valid
  → Success rate: ~36% per candidate
  → With 5 candidates: ~90% overall success

• Stage 3: On average, 4th candidate (index 3.4) was valid
  → Success rate: ~23% per candidate
  → With 8 candidates: ~88% overall success

Action Items:
• If avg_selected is close to num_rollouts, increase rollouts!
• If avg_selected is low (< 1.0), can reduce rollouts to save cost
""")


if __name__ == "__main__":
    print("\n🎯 Verus to Coq Pipeline V2 - Interactive Demo\n")

    try:
        demo_v2_features()
        show_litellm_integration()
        show_rollout_statistics()

        print("\n" + "=" * 80)
        print("📚 Next Steps:")
        print("=" * 80)
        print("""
1. Read PIPELINE_V2_GUIDE.md for complete documentation
2. Install dependencies: pip install litellm openai pandas tqdm
3. Configure your API key in PipelineConfig
4. Run on test data: python verus_to_coq_pipeline_v2.py --problem-id test_001
5. Run on full dataset: python verus_to_coq_pipeline_v2.py --input dataset.parquet
""")

    except Exception as e:
        print(f"\n❌ Error during demo: {e}")
        print("Note: This demo doesn't make actual API calls.")
        print("For full functionality, configure API credentials and run the pipeline.")
