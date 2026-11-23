def test_synthetic_fixtures(synthetic_feature_csv, synthetic_mgf):
    assert synthetic_feature_csv.exists()
    assert synthetic_mgf.exists()

def test_registry(sample_registry):
    assert "data_preprocessing_xcms" in sample_registry
