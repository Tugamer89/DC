.PHONY: release clean

FILES := \
	queue_sim/__init__.py \
	queue_sim/discrete_event_sim.py \
	queue_sim/plot_queues.py \
	queue_sim/queue_sim.py \
	queue_sim/report.pdf \
	queue_sim/run_experiments.sh \
	queue_sim/workloads.py \
	p2p_backup/__init__.py \
	p2p_backup/*.cfg \
	p2p_backup/benchmark_seeds.py \
	p2p_backup/plot_backup.py \
	p2p_backup/report.pdf \
	p2p_backup/*.sh \
	p2p_backup/storage.py \
	README.pdf

ARCHIVE = $(if $(filter %.zip,$(NAME)),$(NAME),$(NAME).zip)

release:
	$(if $(strip $(NAME)),,$(error Missing required argument: NAME (usage: make NAME=DC_Saya_Tuillier.zip)))
	rm -f $(ARCHIVE)
	zip $(ARCHIVE) $(FILES)

clean:
	rm -f *.zip
