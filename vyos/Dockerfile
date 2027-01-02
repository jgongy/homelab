# syntax=docker/dockerfile:1

ARG GO_IMAGE=docker.io/library/golang:1.27.5-bookworm

FROM --platform=$BUILDPLATFORM ${GO_IMAGE} AS go-src
ENV GOPROXY=off \
    GOSUMDB=off
WORKDIR /src
COPY go.mod go.sum ./
COPY vendor/ ./vendor/
COPY config/ ./config/
COPY cmd/ ./cmd/
COPY internal/ ./internal/

FROM go-src AS go-test
RUN CGO_ENABLED=1 go test -mod=vendor -v -race ./... && \
    mkdir -p /out && touch /out/test.ok

FROM go-src AS go-builder
ARG TARGETOS
ARG TARGETARCH
COPY --from=go-test /out/test.ok /tmp/test.ok
RUN CGO_ENABLED=0 GOOS="${TARGETOS}" GOARCH="${TARGETARCH}" \
    go build -mod=vendor -trimpath -ldflags="-s -w" -o /out/vyos-drift-exporter ./cmd/vyos-drift-exporter

FROM gcr.io/distroless/static-debian12:nonroot
COPY --from=go-builder /out/vyos-drift-exporter /vyos-drift-exporter
USER 65532:65532
EXPOSE 9100
ENTRYPOINT ["/vyos-drift-exporter"]
