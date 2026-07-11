#!/usr/bin/env python3


from verus_to_coq_pipeline import (
    PipelineConfig,
    TranslationPipeline,
    setup_logging
)


EXAMPLE_VERUS_CODE = """
verus! {

fn sum_array(arr: &[i32]) -> i32
    requires arr.len() > 0
    ensures result >= 0
{
    let mut sum = 0;
    let mut i = 0;
    
    while i < arr.len()
        invariant 0 <= i <= arr.len()
        invariant sum >= 0
    {
        sum = sum + arr[i];
        assert(sum >= 0);
        i = i + 1;
    }
    
    sum
}

}
"""

def main():
    print("=" * 70)
    print("Verus to Coq Pipeline - Quick Start Example")
    print("=" * 70)


    setup_logging("quickstart.log")


    config = PipelineConfig(
        output_database_file="quickstart_example.db",
        max_workers=1
    )


    pipeline = TranslationPipeline(config)


    print("\n📝 Input Verus Code:")
    print("-" * 70)
    print(EXAMPLE_VERUS_CODE)
    print("-" * 70)

    print("\n🔄 Starting translation...")

    try:
        record = pipeline.translate_function("example_001", EXAMPLE_VERUS_CODE)

        print(f"\n✅ Translation Status: {record.status}")

        if record.status == "success":
            print("\n" + "=" * 70)
            print("STAGE 1: Coq Implementation")
            print("=" * 70)
            print(record.coq_implementation)

            print("\n" + "=" * 70)
            print("STAGE 2: Coq Specification")
            print("=" * 70)
            print(record.coq_specification)

            print("\n" + "=" * 70)
            print("STAGE 3: Coq Proof Sketch (with Triangulation)")
            print("=" * 70)
            print(record.coq_proof_sketch)

            print("\n" + "=" * 70)
            print("Extracted Verus Proof Structure:")
            print("=" * 70)
            print(f"Invariants: {record.verus_invariants}")
            print(f"Asserts: {record.verus_asserts}")

        else:
            print(f"\n❌ Translation failed at: {record.failed_stage}")
            print(f"Error: {record.error_message}")
            if record.failed_raw_output:
                print("\nRaw LLM Output:")
                print(record.failed_raw_output[:500] + "...")


        pipeline.db.save_record(record)
        print(f"\n💾 Results saved to: {config.output_database_file}")

    except Exception as e:
        print(f"\n❌ Fatal error: {e}")
        import traceback
        traceback.print_exc()

    finally:
        pipeline.cleanup()

    print("\n" + "=" * 70)
    print("Quick start example completed!")
    print("=" * 70)

if __name__ == "__main__":
    main()
