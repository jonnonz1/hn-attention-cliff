.PHONY: reproduce scrape charts clean

# Recompute every number in the post and regenerate all charts from the
# CSVs included in the repo. No network access needed.
reproduce:
	python3 analyze.py
	python3 charts.py

# Rebuild the dataset from the Algolia HN API (~30 min cold, resumable).
scrape:
	python3 scrape.py

charts:
	python3 charts.py

clean:
	rm -rf results.json charts/*.svg charts/*.png
