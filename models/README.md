# Flood model files

The trained weights are **not** in this repository. They were trained on the Agriculture-Vision dataset, whose terms allow
non-commercial academic use only and forbid posting the data. It is not clear that trained weights may be shared, so they stay private.

Team members put these two files here:

| file | used for |
|---|---|
| `flood_infrared.onnx` | infrared aerial images (bands NIR, red, green) |
| `flood_colour.onnx` | ordinary colour aerial images |

**Without them everything else works.** Flood claims are then marked "Needs manual assessment".

To try the scanning steps without the real weights, create two stand-ins. They only look at colour, they do not detect floods, and every
result is labelled as a test model:

```
docker compose run --rm --no-deps --user 0:0 -v ./models:/out model python make_test_model.py /out
```

The models are experimental. They were trained on fields in the USA and have not been checked on Indian crops. Paddy fields normally hold
water, which the model can take for a flood. A result only assists the insurance officer.

Data: M. T. Chiu et al., *Agriculture-Vision: A Large Aerial Image Database for Agricultural Pattern Analysis*, CVPR 2020.
