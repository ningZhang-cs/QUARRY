#!/usr/bin/env python3


import os
import sys

def test_litellm_config():


    print("=" * 70)
    print("LiteLLM Configuration Test")
    print("=" * 70)


    try:
        from litellm import completion
        print("✓ LiteLLM is installed")
    except ImportError:
        print("✗ LiteLLM is NOT installed")
        print("  Install with: pip install litellm")
        return False


    api_key = os.environ.get("OPENAI_API_KEY")
    if api_key:
        print(f"✓ OPENAI_API_KEY is set (length: {len(api_key)})")
    else:
        print("✗ OPENAI_API_KEY is NOT set")
        print("  Set with: export OPENAI_API_KEY='your-key'")
        return False


    print("\nTesting LiteLLM with DeepSeek...")

    try:
        response = completion(
            model="openai/deepseek-chat",
            messages=[
                {"role": "system", "content": "You are a helpful assistant."},
                {"role": "user", "content": "Say 'Hello, LiteLLM is working!' in one sentence."}
            ],
            api_base="https://api.deepseek.com",
            temperature=0.7,
            max_tokens=50
        )

        result = response.choices[0].message.content.strip()
        print(f"✓ LiteLLM test successful!")
        print(f"  Response: {result}")
        return True

    except Exception as e:
        print(f"✗ LiteLLM test failed: {e}")
        return False


def test_pipeline_config():


    print("\n" + "=" * 70)
    print("Pipeline Configuration Test")
    print("=" * 70)

    try:
        from verus_to_coq_pipeline import PipelineConfig, EnhancedLLMClient

        config = PipelineConfig(
            model="openai/deepseek-chat",
            base_url="https://api.deepseek.com",
            api_key=os.environ.get("OPENAI_API_KEY", ""),
            use_litellm=True,
            num_rollouts_stage1=2,
        )

        print(f"✓ Pipeline config created")
        print(f"  Model: {config.model}")
        print(f"  Base URL: {config.base_url}")
        print(f"  Use LiteLLM: {config.use_litellm}")
        print(f"  Unsupported params: {config.unsupported_params}")


        print("\nTesting EnhancedLLMClient...")
        client = EnhancedLLMClient(config)

        results = client.generate("Say 'Pipeline test successful!' in one sentence.", n=2)

        if results:
            print(f"✓ Generated {len(results)} responses")
            for i, result in enumerate(results):
                print(f"  Response {i+1}: {result[:80]}...")
            return True
        else:
            print("✗ No responses generated")
            return False

    except Exception as e:
        print(f"✗ Pipeline test failed: {e}")
        import traceback
        traceback.print_exc()
        return False


def main():


    print("\n🔧 Testing LiteLLM Configuration for Verus-to-Coq Pipeline\n")


    test1_passed = test_litellm_config()

    if not test1_passed:
        print("\n❌ Basic LiteLLM test failed. Please fix the configuration first.")
        print("\nQuick fix:")
        print("  1. Install LiteLLM: pip install litellm")
        print("  2. Set API key: export OPENAI_API_KEY='your-deepseek-api-key'")
        print("  3. Run this script again")
        sys.exit(1)


    test2_passed = test_pipeline_config()

    if not test2_passed:
        print("\n❌ Pipeline integration test failed.")
        sys.exit(1)


    print("\n" + "=" * 70)
    print("✅ All tests passed! Your configuration is correct.")
    print("=" * 70)
    print("\nYou can now run the full pipeline:")
    print("  python verus_to_coq_pipeline_v2.py --input verus_data.parquet")
    print("\nOr with custom rollout settings:")
    print("  python verus_to_coq_pipeline_v2.py \\")
    print("      --input verus_data.parquet \\")
    print("      --rollouts-stage1 8 \\")
    print("      --rollouts-stage2 8 \\")
    print("      --rollouts-stage3 8 \\")
    print("      --unsupported-params n")


if __name__ == "__main__":
    main()
