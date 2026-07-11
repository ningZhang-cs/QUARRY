#!/bin/bash

set -e  # Exit on error

echo "========================================================================"
echo "VERUS TO COQ BATCH TRANSLATION BY RECURSION TYPE"
echo "========================================================================"

WORKERS=10
ROLLOUTS_STAGE1=8
ROLLOUTS_STAGE2=8
ROLLOUTS_STAGE3=8

GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m' # No Color

translate_category() {
    local category=$1
    local input_file=$2
    local output_db=$3

    echo ""
    echo "========================================================================"
    echo -e "${YELLOW}Translating: ${category}${NC}"
    echo "========================================================================"
    echo "Input:  ${input_file}"
    echo "Output: ${output_db}"
    echo ""

    if [ ! -f "${input_file}" ]; then
        echo -e "${RED}Error: Input file not found: ${input_file}${NC}"
        return 1
    fi

    python verus_to_coq_pipeline.py \
        --input "${input_file}" \
        --output-db "${output_db}" \
        --workers ${WORKERS} \
        --rollouts-stage1 ${ROLLOUTS_STAGE1} \
        --rollouts-stage2 ${ROLLOUTS_STAGE2} \
        --rollouts-stage3 ${ROLLOUTS_STAGE3}

    if [ $? -eq 0 ]; then
        echo -e "${GREEN}✓ ${category} translation completed${NC}"

        echo ""
        echo "Generating report for ${category}..."
        python verus_to_coq_pipeline.py --report-only --output-db "${output_db}"
    else
        echo -e "${RED}✗ ${category} translation failed${NC}"
        return 1
    fi
}

main() {
    echo "Starting batch translation..."
    echo "Workers: ${WORKERS}"
    echo "Rollouts: Stage1=${ROLLOUTS_STAGE1}, Stage2=${ROLLOUTS_STAGE2}, Stage3=${ROLLOUTS_STAGE3}"
    echo ""

    declare -a categories=(
        "No Recursion:data/verus_no_recursion.json:data/no_recursion_results.db"
        "Structural Recursion:data/verus_structural_recursion.json:data/structural_recursion_results.db"
        "Well-Founded Recursion:data/verus_well_founded_recursion.json:data/well_founded_recursion_results.db"
        "Mutual Recursion:data/verus_mutual_recursion.json:data/mutual_recursion_results.db"
    )

    declare -a success_categories=()
    declare -a failed_categories=()

    for category_info in "${categories[@]}"; do
        IFS=':' read -r category input_file output_db <<< "${category_info}"

        if translate_category "${category}" "${input_file}" "${output_db}"; then
            success_categories+=("${category}")
        else
            failed_categories+=("${category}")
        fi
    done

    echo ""
    echo "========================================================================"
    echo "BATCH TRANSLATION SUMMARY"
    echo "========================================================================"

    if [ ${#success_categories[@]} -gt 0 ]; then
        echo -e "${GREEN}Successful (${#success_categories[@]}):${NC}"
        for cat in "${success_categories[@]}"; do
            echo "  ✓ ${cat}"
        done
    fi

    if [ ${#failed_categories[@]} -gt 0 ]; then
        echo ""
        echo -e "${RED}Failed (${#failed_categories[@]}):${NC}"
        for cat in "${failed_categories[@]}"; do
            echo "  ✗ ${cat}"
        done
    fi

    echo "========================================================================"

    if [ ${#failed_categories[@]} -gt 0 ]; then
        exit 1
    fi
}

main
