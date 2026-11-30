#!/bin/sh
# LocalStack's free edition keeps S3 only in memory (PERSISTENCE=1 is a paid
# feature), so uploaded files vanished on every restart. This runs each time
# LocalStack becomes ready: it puts the saved files back, then keeps copying the
# buckets into the data volume. A file written in the few seconds before a
# restart can still be missed.

STORE=/var/lib/localstack/ragnest-s3
INTERVAL="${S3_MIRROR_INTERVAL_SECONDS:-5}"
mkdir -p "$STORE"

for dir in "$STORE"/*/; do
    [ -d "$dir" ] || continue
    bucket=$(basename "$dir")
    awslocal s3api head-bucket --bucket "$bucket" >/dev/null 2>&1 || awslocal s3 mb "s3://$bucket"
    if ! awslocal s3 sync "$dir" "s3://$bucket" --only-show-errors; then
        # Mirroring now would delete the saved files that did not make it back.
        echo "persist-s3: could not restore $bucket - not mirroring; saved files are in $STORE" >&2
        exit 1
    fi
    echo "persist-s3: restored $bucket"
done

mirror() {
    while true; do
        for bucket in $(awslocal s3api list-buckets --query 'Buckets[].Name' --output text); do
            [ "$bucket" = "None" ] && continue
            mkdir -p "$STORE/$bucket"
            # --delete: a file removed by the app must not come back.
            awslocal s3 sync "s3://$bucket" "$STORE/$bucket" --delete --only-show-errors
        done
        sleep "$INTERVAL"
    done
}

mirror >>/var/lib/localstack/ragnest-s3-mirror.log 2>&1 &
