#!/usr/bin/env python3


import sqlite3
import pandas as pd
import json
from pathlib import Path
from typing import Dict, List
import matplotlib.pyplot as plt
import seaborn as sns


DB_FILES = {
    "No Recursion": "data/no_recursion_results.db",
    "Structural Recursion": "data/structural_recursion_results.db",
    "Well-Founded Recursion": "data/well_founded_recursion_results.db",
    "Mutual Recursion": "data/mutual_recursion_results.db"
}

OUTPUT_DIR = Path("analysis_results")


def get_statistics(db_path: str) -> Dict:

    if not Path(db_path).exists():
        return None

    try:
        conn = sqlite3.connect(db_path)


        df_status = pd.read_sql_query(
            "SELECT status, COUNT(*) as count FROM translations GROUP BY status",
            conn
        )


        df_rollouts = pd.read_sql_query(
            """SELECT 
                AVG(num_rollouts_stage1) as avg_rollouts_s1,
                AVG(num_rollouts_stage2) as avg_rollouts_s2,
                AVG(num_rollouts_stage3) as avg_rollouts_s3,
                AVG(selected_rollout_stage1) as avg_selected_s1,
                AVG(selected_rollout_stage2) as avg_selected_s2,
                AVG(selected_rollout_stage3) as avg_selected_s3
            FROM translations WHERE status = 'success'""",
            conn
        )


        df_failures = pd.read_sql_query(
            "SELECT failed_stage, COUNT(*) as count FROM translations WHERE failed_stage != '' GROUP BY failed_stage",
            conn
        )

        conn.close()


        total = df_status['count'].sum()
        success = df_status[df_status['status'] == 'success']['count'].sum() if 'success' in df_status['status'].values else 0
        success_rate = (success / total * 100) if total > 0 else 0

        return {
            'total': total,
            'success': success,
            'success_rate': success_rate,
            'status_breakdown': df_status.to_dict('records'),
            'rollout_stats': df_rollouts.to_dict('records')[0] if not df_rollouts.empty else {},
            'failure_breakdown': df_failures.to_dict('records')
        }

    except Exception as e:
        print(f"Error reading {db_path}: {e}")
        return None


def generate_comparison_report():

    OUTPUT_DIR.mkdir(exist_ok=True)

    print("=" * 80)
    print("VERUS TO COQ TRANSLATION - RECURSION TYPE COMPARISON")
    print("=" * 80)


    all_stats = {}
    for category, db_path in DB_FILES.items():
        print(f"\nAnalyzing: {category}...")
        stats = get_statistics(db_path)
        if stats:
            all_stats[category] = stats
        else:
            print(f"  Warning: No data available for {category}")

    if not all_stats:
        print("\nNo data available for analysis!")
        return


    print("\n" + "=" * 80)
    print("SUMMARY STATISTICS")
    print("=" * 80)

    summary_data = []
    for category, stats in all_stats.items():
        print(f"\n{category}:")
        print(f"  Total samples: {stats['total']}")
        print(f"  Successful: {stats['success']} ({stats['success_rate']:.2f}%)")

        summary_data.append({
            'Category': category,
            'Total': stats['total'],
            'Success': stats['success'],
            'Success Rate (%)': stats['success_rate']
        })


        print("  Status breakdown:")
        for status_info in stats['status_breakdown']:
            count = status_info['count']
            rate = (count / stats['total'] * 100) if stats['total'] > 0 else 0
            print(f"    {status_info['status']:20s}: {count:4d} ({rate:5.2f}%)")


        if stats['failure_breakdown']:
            print("  Failure by stage:")
            for failure_info in stats['failure_breakdown']:
                print(f"    {failure_info['failed_stage']:10s}: {failure_info['count']:4d}")


        if stats['rollout_stats']:
            print("  Rollout statistics (successful translations):")
            rs = stats['rollout_stats']
            print(f"    Stage 1 - Avg rollouts: {rs.get('avg_rollouts_s1', 0):.1f}, Avg selected: {rs.get('avg_selected_s1', 0):.1f}")
            print(f"    Stage 2 - Avg rollouts: {rs.get('avg_rollouts_s2', 0):.1f}, Avg selected: {rs.get('avg_selected_s2', 0):.1f}")
            print(f"    Stage 3 - Avg rollouts: {rs.get('avg_rollouts_s3', 0):.1f}, Avg selected: {rs.get('avg_selected_s3', 0):.1f}")


    df_summary = pd.DataFrame(summary_data)
    csv_path = OUTPUT_DIR / "comparison_summary.csv"
    df_summary.to_csv(csv_path, index=False)
    print(f"\n✓ Summary saved to: {csv_path}")


    print("\n" + "=" * 80)
    print("COMPARISON TABLE")
    print("=" * 80)
    print(df_summary.to_string(index=False))


    print("\n" + "=" * 80)
    print("KEY INSIGHTS")
    print("=" * 80)


    best_category = df_summary.loc[df_summary['Success Rate (%)'].idxmax()]
    worst_category = df_summary.loc[df_summary['Success Rate (%)'].idxmin()]

    print(f"\n✓ Best performing: {best_category['Category']} ({best_category['Success Rate (%)']:.2f}%)")
    print(f"✗ Worst performing: {worst_category['Category']} ({worst_category['Success Rate (%)']:.2f}%)")


    rate_diff = best_category['Success Rate (%)'] - worst_category['Success Rate (%)']
    print(f"\n  Success rate difference: {rate_diff:.2f} percentage points")


    avg_success_rate = df_summary['Success Rate (%)'].mean()
    print(f"  Average success rate: {avg_success_rate:.2f}%")


    try:
        generate_visualizations(all_stats, df_summary)
    except Exception as e:
        print(f"\nWarning: Could not generate visualizations: {e}")


    json_path = OUTPUT_DIR / "detailed_comparison.json"
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(all_stats, f, indent=2, ensure_ascii=False)
    print(f"\n✓ Detailed report saved to: {json_path}")

    print("\n" + "=" * 80)


def generate_visualizations(all_stats: Dict, df_summary: pd.DataFrame):

    print("\nGenerating visualizations...")


    sns.set_style("whitegrid")
    plt.rcParams['figure.figsize'] = (12, 8)


    fig, ax = plt.subplots(figsize=(10, 6))
    categories = df_summary['Category']
    success_rates = df_summary['Success Rate (%)']

    bars = ax.bar(categories, success_rates, color=['#2ecc71', '#3498db', '#e74c3c', '#f39c12'])
    ax.set_ylabel('Success Rate (%)', fontsize=12)
    ax.set_title('Translation Success Rate by Recursion Type', fontsize=14, fontweight='bold')
    ax.set_ylim(0, 100)


    for bar in bars:
        height = bar.get_height()
        ax.text(bar.get_x() + bar.get_width()/2., height,
                f'{height:.1f}%',
                ha='center', va='bottom', fontsize=10)

    plt.xticks(rotation=15, ha='right')
    plt.tight_layout()
    plt.savefig(OUTPUT_DIR / 'success_rate_comparison.png', dpi=300)
    print(f"  ✓ Saved: {OUTPUT_DIR / 'success_rate_comparison.png'}")
    plt.close()


    fig, ax = plt.subplots(figsize=(12, 6))

    status_data = {}
    for category, stats in all_stats.items():
        status_data[category] = {}
        for status_info in stats['status_breakdown']:
            status = status_info['status']
            count = status_info['count']
            status_data[category][status] = count

    df_status = pd.DataFrame(status_data).T.fillna(0)
    df_status.plot(kind='bar', stacked=True, ax=ax,
                   color=['#2ecc71', '#e74c3c', '#f39c12', '#9b59b6', '#34495e'])

    ax.set_ylabel('Number of Samples', fontsize=12)
    ax.set_title('Translation Status Breakdown by Recursion Type', fontsize=14, fontweight='bold')
    ax.legend(title='Status', bbox_to_anchor=(1.05, 1), loc='upper left')
    plt.xticks(rotation=15, ha='right')
    plt.tight_layout()
    plt.savefig(OUTPUT_DIR / 'status_breakdown.png', dpi=300)
    print(f"  ✓ Saved: {OUTPUT_DIR / 'status_breakdown.png'}")
    plt.close()


    fig, ax = plt.subplots(figsize=(10, 6))

    failure_data = {}
    for category, stats in all_stats.items():
        failure_data[category] = {}
        for failure_info in stats['failure_breakdown']:
            stage = failure_info['failed_stage']
            count = failure_info['count']
            failure_data[category][stage] = count

    if failure_data:
        df_failures = pd.DataFrame(failure_data).T.fillna(0)
        df_failures.plot(kind='bar', ax=ax, color=['#e74c3c', '#f39c12', '#9b59b6'])

        ax.set_ylabel('Number of Failures', fontsize=12)
        ax.set_title('Translation Failures by Stage and Recursion Type', fontsize=14, fontweight='bold')
        ax.legend(title='Failed Stage', bbox_to_anchor=(1.05, 1), loc='upper left')
        plt.xticks(rotation=15, ha='right')
        plt.tight_layout()
        plt.savefig(OUTPUT_DIR / 'failure_by_stage.png', dpi=300)
        print(f"  ✓ Saved: {OUTPUT_DIR / 'failure_by_stage.png'}")
        plt.close()


def main():

    try:
        generate_comparison_report()
        print("\n✓ Analysis complete!")
    except Exception as e:
        print(f"\n✗ Error during analysis: {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    main()
