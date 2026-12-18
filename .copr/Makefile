# COPR "make srpm" source method (SCM packages in brent-holden/teleprompter).
# COPR runs, as root in a Fedora mock chroot:
#   make -f <checkout>/.copr/Makefile srpm outdir=<dir> spec=<spec from package settings>
# and expects the SRPM in $(outdir). Each COPR package sets its own spec
# (packaging/teleprompter.spec or packaging/copr/python3-sherpa-onnx.spec);
# with no spec, both SRPMs are built (handy locally).

TOPDIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))/..)
outdir ?= $(TOPDIR)/dist/srpm
spec ?=

ifeq ($(spec),)
PACKAGES := teleprompter python3-sherpa-onnx
else
PACKAGES := $(basename $(notdir $(spec)))
endif

srpm:
	command -v rpmbuild >/dev/null && command -v curl >/dev/null || \
		dnf -y install rpm-build curl
	$(TOPDIR)/packaging/build-copr-srpms.sh "$(outdir)" $(PACKAGES)

.PHONY: srpm
