#!/bin/bash
# Code-Coder End-to-End Test Script
# Tests all API endpoints and collects bugs

LAB1="192.168.2.203:8080"
LAB2="192.168.2.209:8080"
OUTPUT_DIR="/home/claude/Code-Coder/test-results"
RUN_ID=$1

if [ -z "$RUN_ID" ]; then
    RUN_ID="run-$(date +%s)"
fi

echo "========================================="
echo "Code-Coder E2E Testing - $RUN_ID"
echo "========================================="
echo ""

# Function to test endpoint
test_endpoint() {
    local host=$1
    local endpoint=$2
    local method=$3
    local data=$4
    local lab=$5
    
    if [ -z "$method" ]; then
        method="GET"
    fi
    
    local url="http://$host$endpoint"
    local output_file="$OUTPUT_DIR/${RUN_ID}_${lab}_$(echo $endpoint | tr '/' '_').json"
    
    if [ "$method" = "POST" ] && [ -n "$data" ]; then
        curl -s -X POST -H "Content-Type: application/json" -d "$data" "$url" > "$output_file" 2>&1
    elif [ "$method" = "DELETE" ]; then
        curl -s -X DELETE "$url" > "$output_file" 2>&1
    else
        curl -s "$url" > "$output_file" 2>&1
    fi
    
    local http_code=$(curl -s -o /dev/null -w "%{http_code}" "$url" 2>/dev/null)
    
    if [ "$http_code" = "200" ] || [ "$http_code" = "201" ]; then
        echo "✓ $lab $method $endpoint ($http_code)"
    elif [ "$http_code" = "404" ]; then
        echo "⚠ $lab $method $endpoint ($http_code) - Not Found"
    elif [ "$http_code" = "500" ]; then
        echo "✗ $lab $method $endpoint ($http_code) - SERVER ERROR"
    else
        echo "? $lab $method $endpoint ($http_code)"
    fi
}

echo "--- Health & Status Tests ---"
test_endpoint "$LAB1" "/api/health" "GET" "" "lab1"
test_endpoint "$LAB2" "/api/health" "GET" "" "lab2"
test_endpoint "$LAB1" "/api/dashboard" "GET" "" "lab1"
test_endpoint "$LAB2" "/api/dashboard" "GET" "" "lab2"

echo ""
echo "--- Projects Tests ---"
test_endpoint "$LAB1" "/api/projects" "GET" "" "lab1"
test_endpoint "$LAB2" "/api/projects" "GET" "" "lab2"
test_endpoint "$LAB1" "/api/projects/active" "GET" "" "lab1"
test_endpoint "$LAB2" "/api/projects/active" "GET" "" "lab2"

echo ""
echo "--- Agents Tests ---"
test_endpoint "$LAB1" "/api/agents" "GET" "" "lab1"
test_endpoint "$LAB2" "/api/agents" "GET" "" "lab2"
test_endpoint "$LAB1" "/api/agents/status" "GET" "" "lab1"
test_endpoint "$LAB2" "/api/agents/status" "GET" "" "lab2"

echo ""
echo "--- Orchestrator Tests ---"
test_endpoint "$LAB1" "/api/orchestrator/status" "GET" "" "lab1"
test_endpoint "$LAB2" "/api/orchestrator/status" "GET" "" "lab2"

echo ""
echo "--- Roles Tests ---"
test_endpoint "$LAB1" "/api/roles" "GET" "" "lab1"
test_endpoint "$LAB2" "/api/roles" "GET" "" "lab2"

echo ""
echo "--- Updates Tests ---"
test_endpoint "$LAB1" "/api/updates/status" "GET" "" "lab1"
test_endpoint "$LAB2" "/api/updates/status" "GET" "" "lab2"

echo ""
echo "--- Workspace Tests ---"
test_endpoint "$LAB1" "/api/workspace/tree" "GET" "" "lab1"
test_endpoint "$LAB2" "/api/workspace/tree" "GET" "" "lab2"
test_endpoint "$LAB1" "/api/workspace/stats" "GET" "" "lab1"
test_endpoint "$LAB2" "/api/workspace/stats" "GET" "" "lab2"

echo ""
echo "--- Git Tests ---"
test_endpoint "$LAB1" "/api/git/status" "GET" "" "lab1"
test_endpoint "$LAB2" "/api/git/status" "GET" "" "lab2"

echo ""
echo "========================================="
echo "Test Run Complete: $RUN_ID"
echo "Results saved to: $OUTPUT_DIR"
echo "========================================="
