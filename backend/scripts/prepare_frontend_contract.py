"""Print API endpoints and local frontend base URL for handoff."""
print('API base URL: http://localhost:8000')
for p in ['/api/health','/api/overview','/api/models','/api/transactions','/api/transactions/{transaction_id}','/api/accounts/{account_id}','/api/guardian/evaluate']:
    print(' -',p)
